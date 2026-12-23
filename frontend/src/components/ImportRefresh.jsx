// issue 2034（v10 对齐第 4 步，60-v10 p59-import）：中期材料 › 差距报告 › 导入刷新——客户批注版逐处对比。
// 复用统一导入（六期 A210：api.importFile / importApply）与变更集 ImportDiff：选文件 → 后端整份过机密级检测（guard）→ 按隐藏编号对位 →
// 逐处接受 / 拒绝 → 应用到中期材料（写回对应章节，新修订）。机密级检测只展示后端结果，前端不自己判。
// 没有隐藏编号的段落按内容由 Agent 归类（客户意见 / 待确认事项）后端尚未返回，这里只给说明与禁用按钮（依赖线 1）。
import { useRef, useState } from "react";
import { api } from "../api.js";
import ImportDiff from "./ImportDiff.jsx";
import { StatusChip } from "./kit.jsx";

const STAGES = ["机密级检测", "编号对位", "逐处比对", "写回"];
const ST_FILL = { done: "var(--ok)", mine: "var(--amber)", bad: "var(--crim)", wait: "var(--s3)" };
const ST_NAME = { done: "已完成", mine: "待你处理", bad: "已拦截", wait: "未开始" };
const NO_AGENT = "无编号段落的 Agent 归类还没接入，现在请在页头“导入”的未对位里手选类型";   // 依赖线 1：导入结果返回无编号段落及 Agent 归类
const errText = (e) => (typeof e?.detail === "object" && e.detail?.summary) || (typeof e?.message === "string" && e.message) || "导入失败";

// 导入流水线：四段条，颜色只表示状态
export function stagesOf({ res, blocked, done }) {
  if (blocked) return ["bad", "wait", "wait", "wait"];
  if (!res) return ["wait", "wait", "wait", "wait"];
  const matched = res.status === "matched";
  const n = res.items?.length || 0;
  return ["done", matched ? "done" : "mine", matched && n ? "done" : "wait", done ? "done" : matched && n ? "mine" : "wait"];
}

function PipeSvg({ st, n }) {
  const W = 120;
  return (
    <svg viewBox={`0 0 ${W * STAGES.length + 10} 70`} width={W * STAGES.length + 10} height="70" role="img"
      aria-label={`导入流水线 · ${STAGES.map((s, i) => `${s}${ST_NAME[st[i]]}`).join("，")}`}>
      {STAGES.map((s, i) => (
        <g key={s}>
          <rect x={i * W + 4} y="10" width={W - 12} height="22" rx="4" fill={ST_FILL[st[i]]} fillOpacity={st[i] === "wait" ? 1 : 0.55} />
          <text x={i * W + W / 2 - 2} y="25" textAnchor="middle" fontSize="12" fill="var(--tx)">{s}</text>
          <text x={i * W + W / 2 - 2} y="52" textAnchor="middle" fontSize="11" fill="var(--tx3)">{i === 2 && n ? `${n} 处改动` : ST_NAME[st[i]]}</text>
        </g>
      ))}
    </svg>
  );
}

export default function ImportRefresh({ code, onChanged }) {
  const ref = useRef(null);
  const [file, setFile] = useState(null);
  const [res, setRes] = useState(null);
  const [blocked, setBlocked] = useState(null);   // 后端 guard 拦截：{ summary }
  const [err, setErr] = useState("");
  const [pick, setPick] = useState({});
  const [done, setDone] = useState(null);
  const [busy, setBusy] = useState(false);
  const items = res?.status === "matched" && res.type === "edit" ? res.items || [] : [];
  const accepted = Object.values(pick).filter((v) => v === "accept").length;
  const choose = async (f) => {
    if (!f) return;
    setBusy(true); setErr(""); setBlocked(null); setRes(null); setPick({}); setDone(null); setFile(f);
    try { setRes(await api.importFile(code, f)); } catch (e) {
      if (e?.detail?.blocked) setBlocked({ summary: e.detail.summary }); else setErr(errText(e));
    } finally { setBusy(false); }
  };
  const all = (v) => setPick(Object.fromEntries(items.map((i) => [i.id, v])));
  const apply = async () => {
    const ids = (v) => Object.keys(pick).filter((k) => pick[k] === v);
    setBusy(true); setErr("");
    try { setDone(await api.importApply(code, res.batch, file, ids("accept"), ids("reject"))); onChanged?.(); } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };
  const noItems = items.length ? undefined : "先选客户批注版，逐处对比后再处理";
  return (
    <section className="col g8" aria-label="导入刷新">
      <div className="pnl hero wrap" aria-label="导入概览">
        <PipeSvg st={stagesOf({ res, blocked, done })} n={items.length} />
        <div className="f1">
          <div className="cap">{file ? `本次导入：${file.name}${res?.target ? `（对上 ${res.type_name || "交付件"}）` : ""}` : "还没有导入客户批注版"}</div>
          <div className="sub mt6">先过机密级检测 → 按隐藏编号对位 → 逐处比对 → 逐处接受 / 拒绝 → 写回对应章节。只收本项目从平台导出的文件。</div>
          <div className="row g8 wrap mt8">
            <button type="button" className="u-btn sm" disabled={busy} title="选择客户批注过的差距报告 Word，平台先过机密级检测再逐处对比"
              onClick={() => ref.current?.click()}>逐处对比</button>
            <input ref={ref} type="file" accept=".docx,.pptx" hidden aria-label="选择客户批注版" onChange={(e) => { choose(e.target.files?.[0]); e.target.value = ""; }} />
            <button type="button" className="u-btn sm" disabled={busy || !items.length} title={noItems} onClick={() => all("accept")}>全部接受</button>
            <button type="button" className="u-btn sm" disabled={busy || !items.length} title={noItems} onClick={() => all("reject")}>全部拒绝</button>
            <button type="button" className="u-btn sm pri" disabled={busy || !accepted || !!done} title={!accepted ? "至少接受一处改动后再应用" : undefined}
              onClick={apply}>应用到中期材料{accepted ? `（已接受 ${accepted} 处）` : ""}</button>
          </div>
          {busy && <div className="sub mt6">处理中…</div>}
          {err && <div className="err mt6" role="alert">{err}</div>}
          {done && <div className="sub mt6" role="status">已写回：{done.changed?.length ? done.changed.map((c) => `第 ${c.seq} 章 v${c.version}`).join("、") : "正文没有变化"}{done.review_note ? `；${done.review_note}` : ""}</div>}
        </div>
      </div>

      <section className="pnl pad" aria-label="逐处对比">
        <div className="sb wrap"><h3 className="h2">逐处对比</h3><span className="sub">{items.length ? `${items.length} 处改动 · 已接受 ${accepted}` : "导入后列出每一处改动"}</span></div>
        {items.length ? <ImportDiff items={items} pick={pick} disabled={busy || !!done} onPick={setPick} bulk={false} /> : (
          <div className="row g8 wrap mt6">
            <span className="sub">{res && res.status !== "matched" ? (res.note || "这份文件没有找到本平台的隐藏编号") : res ? "和平台里的一致，没有要写回的改动。" : "还没有改动可比对。"}</span>
            <span className="f1" />
            <button type="button" className="u-btn sm" disabled title={noItems}>接受</button>
            <button type="button" className="u-btn sm" disabled title={noItems}>拒绝</button>
          </div>
        )}
      </section>

      <div className="grid-main">
        <section className="pnl pad" aria-label="对不上编号的内容">
          <div className="sb wrap"><h3 className="h2">对不上编号的内容 · Agent 归类</h3></div>
          {res && res.status !== "matched"
            ? <div className="sub mt6"><span className="mono">{res.filename}</span>：{res.note || "没有找到本平台的隐藏编号"}</div>
            : <div className="sub mt6">客户新增的段落、表格外批注没有隐藏编号时，由 Agent 按内容归为客户意见或待确认事项，只列低把握的给你确认。</div>}
          <div className="row g8 mt6">
            <button type="button" className="u-btn sm" disabled title={NO_AGENT}>确认</button>
            <button type="button" className="u-btn sm ghost" disabled title={NO_AGENT}>改为意见</button>
          </div>
        </section>
        <section className="pnl pad" aria-label="机密级检测">
          <div className="sb wrap"><h3 className="h2">机密级检测</h3><span className="sub">命中整份拦截</span></div>
          {blocked ? (
            <div className="mt6" role="alert"><StatusChip tone="danger">已拦截</StatusChip> <span className="sub">{blocked.summary}</span>
              <div className="sub mt6">整份不进平台；审计只记长度、摘要哈希、命中类别。请让客户改为描述性文字后重新导出。</div></div>
          ) : res ? (
            <div className="mt6"><StatusChip tone="ok">已通过</StatusChip> <span className="sub">平台整份检测未发现机密级内容</span></div>
          ) : <div className="sub mt6">导入时平台先整份过机密级检测（口令、密钥、漏洞细节、网络拓扑与 IP 规划、业务数据与个人信息样本），命中即整份不收。</div>}
        </section>
      </div>
    </section>
  );
}
