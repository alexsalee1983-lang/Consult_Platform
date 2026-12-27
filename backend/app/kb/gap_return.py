"""六期 #1151 D29：来源与采集页“导入回传批次”（54-v4 知识链路 A 界面可见，原来只能命令行 kb-acquire-import）。

- upload：知识管理员上传采集机回传批次的 zip（平铺：manifest.json + 文件）。先在内存里检查是 zip、条目平铺、
  不超上限、带 manifest.json，否则整包拒收；原件只经 storage.py 存进知识区，耗时的核对入库走后台任务 kb.gap_return。
- _job：解压到临时目录，走入库流水线 ingest_run.run（#1249，与命令行 kb-ingest-run、定时任务同一条：核对清单哈希白名单
  → 切条核验直接发布（批次号 G-…）→ 回归评测退化整批撤回 → 排 Agent 抽检），最后 check_intake 推入库报警、
  排法规生命周期复查。同一批次（清单哈希相同）已处理过的不再入库。
审计只记大小、哈希前缀和任务号，不记文件名、网址（核对结果的审计 kb.gap.return 由 import_return 记）。
"""
from __future__ import annotations

import hashlib
import io
import json
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import KNOWLEDGE_ADMIN, roles_of
from ..models import User
from ..services import jobs, storage
from . import acquisition as acq
from . import gap_loop, ingest_run
from . import source_registry as reg

JOB_KIND = "kb.gap_return"
AREA = "knowledge"
MAX_BYTES = 200 * 1024 * 1024          # 上传的 zip
MAX_UNZIPPED = 500 * 1024 * 1024       # 解压后合计，防压缩炸弹
MAX_FILES = 500


def _check_zip(data: bytes) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise reg.SourceError(422, "不是 zip 文件") from None
    with z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        names = [i.filename for i in infos]
        if len(infos) > MAX_FILES + 1 or sum(i.file_size for i in infos) > MAX_UNZIPPED:
            raise reg.SourceError(413, "回传批次文件数或解压后大小超上限")
        if any("/" in n or "\\" in n or n in ("", ".", "..") for n in names):
            raise reg.SourceError(422, "回传批次要平铺（manifest.json 与文件同在 zip 根目录，不能有子目录）")
        if acq.RETURN_MANIFEST not in names:
            raise reg.SourceError(422, f"回传批次缺 {acq.RETURN_MANIFEST}")


def _zip_urls(data: bytes) -> set[str]:
    """回传批次 zip 里 manifest.json 的网址（_check_zip 已查过有 manifest）；读不出就空集，不影响上传。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            rows = json.loads(z.read(acq.RETURN_MANIFEST).decode("utf-8"))["files"]
        return {str(r["url"]) for r in rows if isinstance(r, dict) and r.get("url")}
    except (KeyError, TypeError, ValueError, zipfile.BadZipFile):
        return set()


def upload(db: Session, user: User, data: bytes) -> dict[str, Any]:
    if KNOWLEDGE_ADMIN not in roles_of(db, user.id):
        raise reg.SourceError(403, "只有知识管理员能导入回传批次")
    if not data or len(data) > MAX_BYTES:
        raise reg.SourceError(413, f"文件为空或超过 {MAX_BYTES // 1024 // 1024}MB")
    _check_zip(data)
    if not storage.enabled():
        raise reg.SourceError(503, "对象存储未启用，暂时不能导入")
    sha = hashlib.sha256(data).hexdigest()
    key = f"gap-return/{sha[:16]}.zip"
    storage.put(AREA, key, data)
    job_id = jobs.enqueue(db, JOB_KIND, {"key": key, "user": user.username}, created_by=user.username,
                          max_attempts=1)
    from . import gap_pool                      # #1977：收到回传批次，网址对上的在途下发包标已回传（核对在后台任务里跑）
    gap_pool.mark_returned(db, _zip_urls(data))
    audit.record(db, actor=user.username, action="kb.gap.return_upload", result="allowed", size=len(data),
                 sha256=sha[:16], job_id=job_id)
    return {"job_id": job_id}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext | None) -> None:
    from ..core.db import SessionLocal

    actor = str(payload["user"])
    data = storage.get(AREA, str(payload["key"]))
    from . import gap_pool

    urls = _zip_urls(data)
    try:
        with SessionLocal() as db, tempfile.TemporaryDirectory() as tmp:
            user = db.scalar(select(User).where(User.username == actor))
            if user is None:
                raise RuntimeError("导入人已不存在")
            _check_zip(data)
            batch = Path(tmp) / "batch"
            batch.mkdir()
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for info in z.infolist():
                    if not info.is_dir():
                        (batch / info.filename).write_bytes(z.read(info))
            r = ingest_run.run(db, user, batch, questions=ingest_run.questions_path())
            if r.status == "skipped":                  # #1977：已处理过的批次没进核对，已回传的包退回原状态
                gap_pool.revert_returned(db, urls)
            if r.status == "error":
                raise RuntimeError(r.reason or "入库流水线出错")
            if r.report is None or not r.report.ok:
                return                                  # 已处理过的批次 / 整批拒收（审计 kb.gap.return、kb.ingest_batch 已记）
            gap_loop.check_intake(db, batch, r.report, r.stored, actor=actor)
            if r.stored and r.status != ingest_run.ROLLED_BACK:
                from . import basis_downgrade          # 六期 B59：回传入库当天再跑法规生命周期（与命令行一致）
                jobs.enqueue(db, basis_downgrade.SWEEP_KIND, {"day": date.today().isoformat()}, created_by=actor,
                             max_attempts=2)
    except Exception:
        with SessionLocal() as db:          # 任务异常：包不留在已回传，转整包拒收并出例外卡
            gap_pool.fail_returned(db, urls, actor=actor)
        raise