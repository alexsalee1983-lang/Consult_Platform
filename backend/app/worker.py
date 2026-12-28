"""后台任务 worker：python -m app.worker（docker compose 的 worker 服务）。

循环：领取到期任务 → 执行 → 没有任务时在 Redis 上等唤醒信号（最多 POLL_SECONDS 秒，Redis 不可用就睡眠后轮询）。
- 心跳：独立线程每 HEARTBEAT_INTERVAL 秒写 Redis 键 worker:heartbeat:<编号>（30 秒过期，/api/health 据此显示 worker 是否在线），
  并更新本地文件 /tmp/worker.alive 的时间（容器健康检查用，不依赖 Redis）；长任务执行期间心跳照常续（#1031）。
- 启动后先等 STARTUP_GRACE_SECONDS 秒（环境变量 WORKER_STARTUP_GRACE，默认 120）再做每日、每周、复查扫描，
  它们排的长任务（如 kb.trial_calibration）不占启动后第一个任务窗口，用户任务先领（#1031）。
- #1927 分道：主循环只领日常道（jobs.LANE_SHORT），另起长任务道线程只领 JOB_LONG_KINDS 里的长任务（评测门、批次评测等），
  长任务占槽时入库、知识审核等日常任务照常执行；长任务超过 JOB_LONG_TIMEOUT_SECONDS 秒由 jobs 判失败、释放槽位。
- #2106 知识补全道：另起 JOB_FILL_WORKERS 个线程只领 JOB_FILL_KINDS（kb.source_fill），多份原件并行补全，不占日常道。
- #2110 批量道：另起 JOB_BULK_WORKERS 个线程只领 JOB_BULK_KINDS（kb.evidence_fill 等批量回扫），几百条积压并发消化、不堵日常道。
- #2142 卡住定位：收到 SIGUSR1 把所有线程调用栈打到日志（docker compose kill -s SIGUSR1 worker）；任务道一次执行超过
  JOB_STUCK_DUMP_SECONDS 秒（默认 600，0 关闭）自动转储一次并记 WARNING（app/services/stuck_dump.py）。
- #2343 自愈：超时后仍不结束的处理器线程（僵死线程）达到 JOB_ORPHAN_MAX 时停止领取并退出（退出码 3），由 compose restart 拉起。
- 收到 SIGTERM / SIGINT 时做完当前任务再退出（长任务道最多再等 LANE_STOP_WAIT 秒，没做完的租期过后由别的 worker 重领）。
- 每 SCAN_SECONDS 秒扫描一次到期项目，自动发起删除申请（app/project/deletion.py）；
  推进客户自评包的到期提醒与逾期升级（app/project/selfeval.py，四期 E3②）。
- 每 SCAN_SECONDS 秒排候选影子期扫描任务 kb.candidate_promote（app/kb/candidate.py，三期 B24①；#2248 起由每日改每小时）；
- 每 DAILY_SECONDS 秒（启动宽限期后先做一次）排每日自检、停用长期未登录的账号（app/services/ops.py，二期 C5）；
  按日期切换依据现行状态（app/kb/reg_lifecycle.py，三期 B26）；存当天知识健康快照（app/kb/health_snapshot.py，六期 B56）并按需排每月知识建设计划（app/kb/month_plan.py，六期 B50），存前导入控制项目录、按条款补挂控制项（app/kb/controls.py、control_link.py，#744），
  KB_CONTROL_LINK_AGENT 打开时再排 Agent 按清单判断挂接的分批任务 kb.control_link_agent；
  本月还没做人改动回流月度汇总就排 b51.revision_monthly（app/kb/revision_monthly.py，六期 B51）。
- 每 KB_INGEST_SCAN_SECONDS 秒（默认 900，启动宽限期后先做一次）扫 KB_INGEST_DIR，有新回传批次就排 kb.ingest_run（app/kb/ingest_run.py，#1928 回传即排）。
- 每 RECHECK_SECONDS 秒扫描一次交付件里的知识引用，标记使用反馈待复查（app/kb/recheck.py，二期 B13）。
- 同一节奏扫描有效期到期的知识条目，无异常自动续期、有异常转复核（app/kb/auto_renew.py，六期 B81）。
- 每 WEEKLY_SECONDS 秒（启动宽限期后先做一次）排知识缺口池每周计划 kb.gap_week（app/kb/gap_pool.py，三期 B25②）。
- 每 SCAN_SECONDS 秒（启动宽限期后先做一次）跑知识流水线节拍（app/kb/flow_beat.py，#2272 N5）：五环节近 6 小时零流出告警、
  北京时间 09:00 后记日报、周计划按存量触发（在途直接采集不足一轮上限且有待排缺口就排 kb.gap_week，不等一周）。
- 不做数据库迁移（由 backend 启动时完成），compose 里 worker 在 backend 健康后才启动。
"""
from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .core import audit, metrics
from .core.config import get_settings
from .core.db import SessionLocal
from .kb import agent_review, agent_sample, basis_downgrade, batches, candidate, cell_recheck, control_link, defect_estimate, deid_flow, evidence_fill, gap_manual, gap_pool, gap_return, ingest_run, intake, month_plan, reconfirm_agent, revision_monthly, search, source_fill, trial_calibration  # noqa: F401  注册 kb.parse、kb.deid、kb.embed、kb.agent_review、kb.candidate_promote、kb.batch_* 等任务处理器
from .project import autoflow, deletion, evidence, form_import, materials, my_tasks, plan_review, task_store, quality, retro, revise, rework, runs, selfeval, stages, survey_prep, survey_qedit  # noqa: F401  注册 project.parse、project.delete 等
from .services import eval_gate, jobs, ops, runtime_config, stuck_dump  # noqa: F401  eval_gate 注册 eval_gate.run

POLL_SECONDS = 5
RELEASE_SECONDS = 60      # 总成附录 F.3：多久看一次模型是否恢复、放出排队任务
TASKS_SCAN_SECONDS = 30   # 六期 A195：业务表有写入后多久内刷新“我的任务”待办表
SCAN_SECONDS = 3600        # 到期删除扫描间隔（平台规则自动发起到期删除，M4 ②）
DAILY_SECONDS = 86400      # 每日自检、长期未登录停用（二期 C5 O5、O7）
RECHECK_SECONDS = 86400    # 使用反馈待复查扫描间隔（二期 B13，app/kb/recheck.py）
WEEKLY_SECONDS = 7 * 86400  # 知识缺口池每周计划（三期 B25②）
ASSIGN_SECONDS = 300        # 知识待审按专长派卡落库（#902）
HEARTBEAT_TTL = 30
HEARTBEAT_INTERVAL = 10    # 心跳线程间隔，小于 TTL 的一半
STARTUP_GRACE_SECONDS = int(os.environ.get("WORKER_STARTUP_GRACE", "120"))  # 启动后多久再做每日/每周/复查扫描
LANE_STOP_WAIT = 5          # 退出时等长任务道线程的秒数
HEARTBEAT_PREFIX = "worker:heartbeat:"
ALIVE_FILE = Path(os.environ.get("WORKER_ALIVE_FILE", "/tmp/worker.alive"))  # nosec B108  容器内存活标记，不含数据

log = logging.getLogger("worker")
_stop = False
_watchdog = stuck_dump.Watchdog()   # #2142 B：一次执行超过 JOB_STUCK_DUMP_SECONDS 秒自动转储线程调用栈


def worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


def _redis():
    try:
        import redis

        return redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=2, socket_timeout=POLL_SECONDS + 2)
    except Exception:  # noqa: BLE001
        return None


def heartbeat(r, wid: str) -> None:
    try:
        ALIVE_FILE.touch()
    except OSError:
        pass
    if r is not None:
        try:
            r.set(HEARTBEAT_PREFIX + wid, int(time.time()), ex=HEARTBEAT_TTL)
        except Exception:  # noqa: BLE001  Redis 暂时不可用：任务照常执行，健康检查会显示 worker 状态未知
            pass


def start_heartbeat(r, wid: str, interval: float = HEARTBEAT_INTERVAL) -> threading.Event:
    """起心跳线程（守护线程），返回停止信号；主循环在跑长任务时心跳照常续（#1031）。"""
    stop = threading.Event()

    def _loop() -> None:
        while not stop.is_set():
            heartbeat(r, wid)
            stop.wait(interval)

    threading.Thread(target=_loop, name="worker-heartbeat", daemon=True).start()
    return stop


def _check_orphans() -> bool:
    """#2343：僵死线程数达到 JOB_ORPHAN_MAX（0 = 不自退）就置停止标志，返回 True；worker 做完当前任务后退出、由 compose 拉起。"""
    global _stop
    n, limit = jobs.orphan_count(), jobs.orphan_max()
    if limit and n >= limit:
        if not _stop:
            log.error("僵死线程 %d 个，达到上限 %d，worker 退出等 compose 重启", n, limit)
        _stop = True
        return True
    return False


def lane_loop(lane: str, wid: str, stop: Callable[[], bool], idle: Callable[[], None] | None = None) -> None:
    """一条任务道的领取循环（#1927）：领到就执行，领不到就等 POLL_SECONDS 秒；stop() 为真时做完当前任务退出。"""
    while not stop():
        try:
            with _watchdog.track(lane, wid), SessionLocal() as db:
                status = jobs.run_once(db, wid, lane=lane)
        except Exception as e:  # noqa: BLE001  数据库暂时不可用等：记类型，稍后重试
            log.warning("%s 道领取或执行任务出错：%s", lane, type(e).__name__)
            time.sleep(POLL_SECONDS)
            continue
        if _check_orphans():
            break
        if status is None:
            (idle or (lambda: time.sleep(POLL_SECONDS)))()
        else:
            log.info("%s 道任务完成，状态 %s", lane, status)


def start_long_lane(wid: str) -> threading.Thread:
    t = threading.Thread(target=lane_loop, args=(jobs.LANE_LONG, f"{wid}-long", lambda: _stop),
                         name="worker-long-lane", daemon=True)
    t.start()
    return t


def start_fill_lanes(wid: str) -> list[threading.Thread]:
    """#2106 知识补全道：JOB_FILL_WORKERS 个线程并行领取 JOB_FILL_KINDS（kb.source_fill），不占日常道。"""
    out = []
    for i in range(jobs.fill_workers() if jobs.fill_kinds() else 0):
        t = threading.Thread(target=lane_loop, args=(jobs.LANE_FILL, f"{wid}-fill{i}", lambda: _stop),
                             name=f"worker-fill-lane-{i}", daemon=True)
        t.start()
        out.append(t)
    return out


def start_bulk_lanes(wid: str, n: int | None = None) -> list[threading.Thread]:
    """#2110 批量道：开 JOB_BULK_WORKERS 个线程并发领批量回扫任务（kb.evidence_fill 等），不占日常道。"""
    out = []
    for i in range(jobs.bulk_workers() if n is None else n):
        t = threading.Thread(target=lane_loop, args=(jobs.LANE_BULK, f"{wid}-bulk{i}", lambda: _stop),
                             name=f"worker-bulk-lane-{i}", daemon=True)
        t.start()
        out.append(t)
    return out


def online_workers() -> int:
    """在线 worker 数（心跳未过期的）。Redis 不可用时抛异常，由调用方处理。"""
    import redis

    r = redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=1, socket_timeout=1)
    return sum(1 for _ in r.scan_iter(HEARTBEAT_PREFIX + "*", count=100))


def _wait(r) -> None:
    if r is not None:
        try:
            r.brpop([jobs.WAKE_KEY], timeout=POLL_SECONDS)
            return
        except Exception:  # noqa: BLE001
            pass
    time.sleep(POLL_SECONDS)


def _handle_signal(signum, frame) -> None:  # noqa: ARG001
    global _stop
    _stop = True
    log.info("收到停止信号，做完当前任务后退出")


def _scan_due() -> None:
    """平台规则：为保留期已到期的项目发起删除申请，等业务负责人确认（可重复执行，多个 worker 同时跑也不会重复发起）。"""
    try:
        with SessionLocal() as db:
            made = deletion.scan_due(db)
        if made:
            log.info("发起到期删除申请 %d 个", len(made))
    except Exception as e:  # noqa: BLE001
        log.warning("到期删除扫描出错：%s", type(e).__name__)


def _release_model_jobs() -> None:
    """总成附录 F.3：模型恢复后把等模型恢复的任务按入队先后放出。"""
    try:
        with SessionLocal() as db:
            n = jobs.release_waiting(db)
        if n:
            log.info("模型已恢复，放出排队任务 %d 个", n)
    except Exception as e:  # noqa: BLE001
        log.warning("放出等模型恢复的任务出错：%s", type(e).__name__)


def _scan_selfeval() -> None:
    """平台规则（E3②）：客户自评包到期前一天、当天提醒，逾期 2 天升级项目经理（可重复执行，每级只提醒一次）。"""
    try:
        with SessionLocal() as db:
            made = selfeval.scan_reminders(db)
        if made:
            log.info("客户自评包提醒与升级 %d 个", len(made))
    except Exception as e:  # noqa: BLE001
        log.warning("客户自评包提醒扫描出错：%s", type(e).__name__)


def _scan_loops() -> None:
    """四期 A31：确认卡 3 个工作日提醒、7 天升级项目经理；签署件引用条目下线发勘误卡（可重复执行）。"""
    from .project import loops

    try:
        with SessionLocal() as db:
            reminded = loops.scan_reminders(db)
            errata = loops.scan_errata(db)
        if reminded or errata:
            log.info("确认卡提醒与升级 %d 张，勘误卡 %d 张", reminded, errata)
    except Exception as e:  # noqa: BLE001
        log.warning("交付侧闭环扫描出错：%s", type(e).__name__)


def _scan_kb_remind() -> None:
    """#1234 K2 ③b：知识待审版本 3 个工作日提醒、7 天升级的阶段落库（可重复执行，同一级只记一次）。"""
    from .kb import review

    try:
        with SessionLocal() as db:
            moved = review.remind(db)
        if moved:
            log.info("知识待审版本提醒与升级 %d 条", len(moved))
    except Exception as e:  # noqa: BLE001
        log.warning("知识待审提醒扫描出错：%s", type(e).__name__)


def _scan_reconfirm() -> None:
    """平台规则（人工环节复查 K7）：复审到期的公开知识条目排知识审核 Agent 复查（可重复执行，本周期查过的不再排）。"""
    try:
        with SessionLocal() as db:
            made = reconfirm_agent.scan_due(db)
        if made:
            log.info("复审到期，排知识审核 Agent 复查 %d 条", len(made))
    except Exception as e:  # noqa: BLE001
        log.warning("复审到期扫描出错：%s", type(e).__name__)


def _auto_flow() -> None:
    """平台规则（C5）：证据齐了自动发起交付链、写好的交付件自动评审（app/project/autoflow.py；可重复执行）。"""
    try:
        with SessionLocal() as db:
            started = autoflow.scan_runs(db)
            reviewed = autoflow.scan_reviews(db)
            moved = stages.scan(db)                     # 四期 A27：本阶段交付件全部签署即进入下一阶段
            from .project import d2pack
            d2pack.scan(db)                             # 五期 A58：D1 已签、D2 还没生成的兜底
        if started or reviewed or moved:
            log.info("自动发起交付链 %d 个、质量评审 %d 个、阶段推进 %d 个", len(started), len(reviewed), len(moved))
    except Exception as e:  # noqa: BLE001
        log.warning("交付流程自动推进出错：%s", type(e).__name__)


def _scan_recheck() -> None:
    """平台规则：顾问常删掉 Agent 引用的知识条目标为待复查，进抽检队列（可重复执行）。"""
    from .kb import recheck

    try:
        with SessionLocal() as db:
            made = recheck.scan(db)
        if made:
            log.info("标记待复查的知识条目 %d 条", len(made))
    except Exception as e:  # noqa: BLE001
        log.warning("待复查扫描出错：%s", type(e).__name__)


def _scan_auto_renew() -> None:
    """六期 B81：有效期到期的知识条目先比对签字改动与顾问反馈，无异常自动续期，有异常标待复查（app/kb/auto_renew.py）。"""
    from .kb import auto_renew

    try:
        with SessionLocal() as db:
            out = auto_renew.scan(db)
        if out["renewed"] or out["flagged"]:
            log.info("到期续期 %d 条、转复核 %d 条", len(out["renewed"]), len(out["flagged"]))
    except Exception as e:  # noqa: BLE001
        log.warning("到期续期扫描出错：%s", type(e).__name__)


def _scan_assign() -> None:
    """四期 B44④ 按专长派卡落库（#902：从“我的任务”等读路径移到这里与档案变更时；读路径按同一规则现算，不写库）。"""
    from .kb import expert_ux

    try:
        with SessionLocal() as db:
            expert_ux.assign_pending(db)
    except Exception as e:  # noqa: BLE001
        log.warning("按专长派卡出错：%s", type(e).__name__)


def _scan_tasks() -> None:
    """六期 A195：表版本变了或到兜底时长，排一个 tasks.refresh 只重算过期的来源（app/project/task_store.py）。"""
    try:
        with SessionLocal() as db:
            task_store.scan(db)
    except Exception as e:  # noqa: BLE001
        log.warning("待办表扫描出错：%s", type(e).__name__)


def _scan_ingest() -> None:
    """#1928 回传即排：KB_INGEST_DIR 有新回传批次就排 kb.ingest_run（日常道；已有没做完的不重复排，
    处理过的批次含出错进例外清单的不再自动排，重新提交走例外清单）。"""
    try:
        with SessionLocal() as db:
            job = ingest_run.enqueue_due(db)
        if job:
            log.info("见到新回传批次，排入库任务 %d", job)
    except Exception as e:  # noqa: BLE001
        log.warning("入库扫描出错：%s", type(e).__name__)


def _kb_flow() -> None:
    """#2272 N5：知识流水线每小时一轮——五环节近 6 小时零流出告警（报警卡 flow_stall）、北京时间 09:00 后记日报、
    周计划按存量触发（app/kb/flow_beat.py）。"""
    from .kb import flow_beat

    try:
        with SessionLocal() as db:
            flow_beat.tick(db)
    except Exception as e:  # noqa: BLE001
        log.warning("知识流水线节拍出错：%s", type(e).__name__)


def _kb_disposition() -> None:
    """#2186 P1：全部在审知识版本每小时逐条定去向并执行（驳回、重采、排补全 / Agent、人工卡），
    无去向 == 0；某去向停滞写错误日志（看门狗按 kb.disposition 审计报条数与近 2 小时发布量）。"""
    from .kb import disposition

    try:
        with SessionLocal() as db:
            r = disposition.execute(db)
        if r["none"]:
            log.error("知识在审有 %d 条无去向", r["none"])
    except Exception as e:  # noqa: BLE001
        log.warning("知识在审去向执行出错：%s", type(e).__name__)


def _candidate_scan() -> None:
    """#2248：候选影子期扫描每小时排一次（原每日一次，晋级与补排抽检要等一整天）；已有没做完的不重复排，
    同一时刻只跑一轮（candidate.scan_lock）。"""
    try:
        with SessionLocal() as db:
            candidate.enqueue(db)
    except Exception as e:  # noqa: BLE001
        log.warning("候选扫描排队出错：%s", type(e).__name__)


def _verify_audit() -> None:
    """每小时校验一次审计哈希链，结果进指标（cp_audit_chain_ok），失败时告警（docs/监控.md）。
    六期 A152：结果也记一条 audit.verify（操作人 platform），审计页显示“最近自动校验”；
    失败时审计页出红条、业务负责人“我的任务”出卡（app/project/my_tasks.py），下一次校验通过即解除。"""
    try:
        with SessionLocal() as db:
            r = audit.verify_chain(db)
            ok = r.ok
            audit.record(db, actor=audit.AUTO_ACTOR, action=audit.VERIFY_ACTION, result="allowed" if ok else "error",
                         checked=r.checked, head_id=r.head_id, error_id=r.error_id)
    except Exception as e:  # noqa: BLE001
        log.warning("审计链校验出错：%s", type(e).__name__)
        return
    metrics.AUDIT_CHAIN_OK.set(1 if ok else 0)
    metrics.AUDIT_CHAIN_VERIFIED.set_to_current_time()
    if not ok:
        log.error("审计哈希链校验未通过，请运行 python -m app.cli verify-audit 查看")


def _daily() -> None:
    """O5：排一个自检任务（已有没做完的不重复排）；O7：停用长期未登录的账号（B24① 候选晋级 #2248 起改每小时 _candidate_scan）。"""
    from sqlalchemy import select

    from .models import Job

    try:
        with SessionLocal() as db:
            pending = db.scalar(select(Job.id).where(Job.kind == "system.selfcheck",
                                                     Job.status.in_((jobs.QUEUED, jobs.RUNNING))).limit(1))
            if pending is None:
                jobs.enqueue(db, "system.selfcheck", created_by="platform", max_attempts=1)
            made = ops.disable_inactive(db)
            revision_monthly.enqueue_due(db)   # 六期 B51：本月还没汇总就排一次人改动回流月度汇总
        if made:
            log.info("停用长期未登录的账号 %d 个", len(made))
    except Exception as e:  # noqa: BLE001
        log.warning("每日运维任务出错：%s", type(e).__name__)
    _kb_backlog()
    _reg_lifecycle()
    _scan_chases()
    _grade_scan()
    _control_link()
    _health_snapshot()
    _eval_gate_scan()
    _deid_sample_expire()


def _kb_backlog() -> None:
    """六期 B86（#2117）：知识积压每日补扫，只排队、已有同类在跑不重复排——SRC 积压回扫（回传批次 + 库内）、
    补依据回扫（已排队、执行中的版本不再排）、平台核验候选 Agent 抽检补排（已在队列的版本不再排）。"""
    for name, fn in (("SRC 积压回扫", source_fill.enqueue_daily),
                     ("补依据回扫", lambda db: len(evidence_fill.backfill(db, "platform").queue)),
                     ("Agent 抽检补排", lambda db: agent_sample.enqueue(db, "platform"))):
        try:
            with SessionLocal() as db:
                n = fn(db)
            if n:
                log.info("知识积压每日补扫：%s 已排队", name)
        except Exception as e:  # noqa: BLE001
            log.warning("知识积压每日补扫（%s）出错：%s", name, type(e).__name__)


def _scan_chases() -> None:
    """六期 A108：资料承诺日期已到仍未提供的，排催收函起草（Agent 拟稿，人审后标待发；可重复执行）。"""
    try:
        with SessionLocal() as db:
            made = materials.scan_chases(db)
        if made:
            log.info("资料催收函起草 %d 个项目", len(made))
    except Exception as e:  # noqa: BLE001
        log.warning("资料催收扫描出错：%s", type(e).__name__)


def _deid_sample_expire() -> None:
    """六期 B52：抽中抽检的原件超过保留天数仍未检的，按机器结论通过并删原件（负责人 2026-12-05）。"""

    try:
        with SessionLocal() as db:
            n = deid_flow.expire_samples(db)
        if n:
            log.info("抽检超时未检 %d 份，已按机器结论通过并删原件", n)
    except Exception as e:  # noqa: BLE001
        log.warning("抽检超时清理出错：%s", type(e).__name__)


def _control_link() -> None:
    """六期 #744：导入控制项目录、条目按引到的条款补挂控制项（都幂等），在存健康快照前跑。"""
    from .kb import controls

    try:
        with SessionLocal() as db:
            added = controls.import_files(db)
        if any(added.values()):
            log.info("导入控制项目录：%s", added)
    except Exception as e:  # noqa: BLE001
        log.warning("导入控制项目录出错：%s", type(e).__name__)
    try:
        from .kb import link_pool

        with SessionLocal() as db:
            rl = link_pool.relink(db)         # 六期 B64：产品配置、映射或目录换版时自动重挂（指纹没变不跑）
            ex = link_pool.expire(db)         # 六期 B83：待挂载池满 60 天降为普通参考，记审计
        if rl:
            log.info("换版重挂：%s", rl)
        if ex:
            log.info("待挂载池满 60 天降为普通参考 %d 条", ex)
    except Exception as e:  # noqa: BLE001
        log.warning("换版重挂出错：%s", type(e).__name__)
    try:
        with SessionLocal() as db:
            r = control_link.backfill(db)
        if r["linked"]:
            log.info("条目补挂控制项 %d 条（扫描 %d 条）", r["linked"], r["scanned"])
    except Exception as e:  # noqa: BLE001
        log.warning("条目补挂控制项出错：%s", type(e).__name__)
    if not get_settings().kb_control_link_agent:
        return
    try:
        with SessionLocal() as db:
            if control_link.enqueue_agent(db) is not None:
                log.info("已排控制项挂接 Agent 分批任务")
    except Exception as e:  # noqa: BLE001
        log.warning("排控制项挂接 Agent 任务出错：%s", type(e).__name__)


def _health_snapshot() -> None:
    """六期 B56：存当天知识健康快照（一天一份，已有不重复存）。"""
    from .kb import health_snapshot

    try:
        with SessionLocal() as db:
            health_snapshot.take(db)
    except Exception as e:  # noqa: BLE001
        log.warning("知识健康快照出错：%s", type(e).__name__)
    try:                                # 六期 B50：每月 1 日排本月知识建设计划；缺口池或专家工时变了就重排
        with SessionLocal() as db:
            month_plan.ensure(db)
    except Exception as e:  # noqa: BLE001
        log.warning("每月知识建设计划出错：%s", type(e).__name__)
    from .kb import approval_sample

    try:                                # 六期 B72 防刷绿：几乎不改稿的采纳按比例进抽检队列
        with SessionLocal() as db:
            approval_sample.run(db)
    except Exception as e:  # noqa: BLE001
        log.warning("认可类抽检出错：%s", type(e).__name__)
    try:                                # 六期 B57：距上次试写校准满一个月排一次（kb.trial_calibration）
        with SessionLocal() as db:
            if trial_calibration.enqueue_due(db) is not None:
                log.info("已排月度试写校准任务")
    except Exception as e:  # noqa: BLE001
        log.warning("排试写校准任务出错：%s", type(e).__name__)


def _eval_gate_scan() -> None:
    """五期 F7：md、产品配置、模型目录随部署变更后自动排回归评测（指纹没变、已有没做完的不重复排）。"""
    try:
        with SessionLocal() as db:
            job = eval_gate.scan(db)
        if job:
            log.info("配置变更，排回归评测任务 %d", job)
    except Exception as e:  # noqa: BLE001
        log.warning("回归评测扫描出错：%s", type(e).__name__)


def _grade_scan() -> None:
    """四期 B43：条目分级（候选 → 可用 → 推荐）按使用信号升降，只读库内计数、不调模型。"""
    from .kb import grade

    try:
        with SessionLocal() as db:
            r = grade.scan(db)
        if any(r.counts().values()):
            log.info("条目分级：%s", r.counts())
    except Exception as e:  # noqa: BLE001
        log.warning("条目分级任务出错：%s", type(e).__name__)


def _reg_lifecycle() -> None:
    """三期 B26：按施行日、废止日切换依据现行状态，处理替代关系（可重复执行）。"""
    from datetime import date

    from .kb import reg_lifecycle

    try:
        with SessionLocal() as db:
            r = reg_lifecycle.run(db, date.today())
        if r.changes:
            log.info("法规生命周期：状态变化 %d 条，已登记 %d 条", len(r.changes), r.counts()["applied"])
    except Exception as e:  # noqa: BLE001
        log.warning("法规生命周期任务出错：%s", type(e).__name__)


def _weekly() -> None:
    """B25②：排一个缺口池每周计划任务（已有没做完的不重复排）。"""
    from sqlalchemy import select

    from .models import Job

    try:
        with SessionLocal() as db:
            pending = db.scalar(select(Job.id).where(Job.kind == gap_pool.JOB_KIND,
                                                     Job.status.in_((jobs.QUEUED, jobs.RUNNING))).limit(1))
            if pending is None:
                jobs.enqueue(db, gap_pool.JOB_KIND, created_by="platform", max_attempts=2)
    except Exception as e:  # noqa: BLE001
        log.warning("缺口池每周计划出错：%s", type(e).__name__)


def _sync_runtime_config() -> None:
    """四期 G3②：追上页面改过的运行层配置（阈值、开关、模型绑定）。"""
    try:
        with SessionLocal() as db:
            runtime_config.sync(db)
    except Exception as e:  # noqa: BLE001
        log.warning("运行层配置同步出错：%s", type(e).__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    jobs.validate_handlers()   # 签名不一致直接拒绝启动（四期 G7）
    wid = worker_id()
    r = _redis()
    log.info("worker %s 启动，任务种类：%s", wid, ", ".join(jobs.registered()))
    metrics.start_server(get_settings().metrics_port)
    hb_stop = start_heartbeat(r, wid)
    stuck_dump.register_signal_dump()   # #2142 A：docker compose kill -s SIGUSR1 worker → 线程调用栈进日志
    wd_stop = _watchdog.start()
    long_lane = start_long_lane(wid)
    fill_lanes = start_fill_lanes(wid)
    bulk_lanes = start_bulk_lanes(wid)
    last_scan = None
    last_tasks = 0.0
    last_release = 0.0
    # 每日、每周、复查扫描延后到启动宽限期之后（#1031）：把“上次做的时间”往前推到宽限期结束时正好到期
    start = time.monotonic()
    last_daily = start - DAILY_SECONDS + STARTUP_GRACE_SECONDS
    last_weekly = start - WEEKLY_SECONDS + STARTUP_GRACE_SECONDS
    last_recheck = start - RECHECK_SECONDS + STARTUP_GRACE_SECONDS
    last_assign = start - ASSIGN_SECONDS + STARTUP_GRACE_SECONDS
    ingest_every = get_settings().kb_ingest_scan_seconds
    last_ingest = start - ingest_every + STARTUP_GRACE_SECONDS
    last_flow = start - SCAN_SECONDS + STARTUP_GRACE_SECONDS    # #2272：宽限期后先跑一轮，之后每小时
    while not _stop:
        if last_scan is None or time.monotonic() - last_scan >= SCAN_SECONDS:
            last_scan = time.monotonic()
            _sync_runtime_config()
            _scan_due()
            _scan_selfeval()
            _scan_loops()
            _scan_kb_remind()
            _scan_reconfirm()
            _auto_flow()
            _kb_disposition()
            _candidate_scan()
            _verify_audit()
        if time.monotonic() - last_release >= RELEASE_SECONDS:
            last_release = time.monotonic()
            _release_model_jobs()
        if time.monotonic() - last_tasks >= TASKS_SCAN_SECONDS:
            last_tasks = time.monotonic()
            _scan_tasks()
        if time.monotonic() - last_assign >= ASSIGN_SECONDS:
            last_assign = time.monotonic()
            _scan_assign()
        if time.monotonic() - last_ingest >= ingest_every:
            last_ingest = time.monotonic()
            _scan_ingest()
        if time.monotonic() - last_flow >= SCAN_SECONDS:
            last_flow = time.monotonic()
            _kb_flow()
        if time.monotonic() - last_daily >= DAILY_SECONDS:
            last_daily = time.monotonic()
            _daily()
        if time.monotonic() - last_weekly >= WEEKLY_SECONDS:
            last_weekly = time.monotonic()
            _weekly()
        if time.monotonic() - last_recheck >= RECHECK_SECONDS:
            last_recheck = time.monotonic()
            _scan_recheck()
            _scan_auto_renew()
        try:
            with _watchdog.track(jobs.LANE_SHORT, wid), SessionLocal() as db:
                status = jobs.run_once(db, wid, lane=jobs.LANE_SHORT)
        except Exception as e:  # noqa: BLE001  数据库暂时不可用等：记类型，稍后重试
            log.warning("领取或执行任务出错：%s", type(e).__name__)
            time.sleep(POLL_SECONDS)
            continue
        if _check_orphans():
            break
        if status is None:
            _wait(r)
        else:
            log.info("任务完成，状态 %s", status)
    long_lane.join(LANE_STOP_WAIT)
    for t in fill_lanes + bulk_lanes:
        t.join(LANE_STOP_WAIT)
    hb_stop.set()
    wd_stop.set()
    if r is not None:
        try:
            r.delete(HEARTBEAT_PREFIX + wid)
        except Exception:  # noqa: BLE001
            pass
    log.info("worker %s 已退出", wid)
    if _check_orphans():
        raise SystemExit(3)


if __name__ == "__main__":
    main()
