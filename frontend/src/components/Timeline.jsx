// 六期 A197（#1441）：项目与对象“动态”时间线。每一步谁做的；平台自动推进的写明规则名、原因和规则版本，让自动化可被信任。
// 接口 GET /api/projects/{code}/timeline（数据取审计，不记原文）；默认折叠，展开才取数，不拖慢首屏。
// deliverable 给编号时只出该交付件的动态（对象页）。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { LoadFail } from "./common.jsx";
import OutputMarks from "./OutputMarks.jsx";
import { delivName } from "../delivNames.js";
import Time from "./Time.jsx";

const PHASE_KEYS = [["from_phase", "从"], ["to_phase", "到"]];

function Step({ it }) {
  const phases = PHASE_KEYS.filter(([k]) => it.detail?.[k]).map(([k, w]) => `${w}${it.detail[k]}`).join(" ");
  return (
    <li className="col g4" data-step={it.id}>
      <div className="row g8 wrap">
        <Time at={it.at} />
        <b>{it.name}</b>
        {it.object && <span className="u-chip c-n">{delivName(it.object)}</span>}
        {phases && <span className="sub">{phases}</span>}
        <span className="sub">· {it.actor}</span>
        <OutputMarks marks={it.marks} />
      </div>
      {it.rule && (
        <div className="sub" data-rule={it.rule.code}>
          规则：{it.rule.name}（{it.rule.version}，{it.rule.ref}）· 原因：{it.rule.why}
        </div>
      )}
    </li>
  );
}

// eager：放在抽屉里（驾驶舱“动态时间线”按钮，issue 2002）时一打开就取数并展开
export default function Timeline({ code, deliverable = "", title = "动态", eager = false }) {
  const [items, setItems] = useState(null);
  const [next, setNext] = useState(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);

  async function load(before = null) {
    setBusy(true);
    setFailed(false);
    try {
      const d = await api.timeline(code, { deliverable, before });
      setItems((old) => (before ? [...(old || []), ...d.items] : d.items));
      setNext(d.next_before);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => { if (eager) load(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps -- 只在打开抽屉时取一次

  return (
    <details className="pnl pad" open={eager || undefined} aria-label={title} onToggle={(e) => { if (e.currentTarget.open && items === null && !busy) load(); }}>
      <summary>{title} <span className="sub">每一步谁做的；平台自动做的写明规则与原因</span></summary>
      {failed && <LoadFail what="动态" onRetry={() => load(items?.length ? next : null)} />}
      {items === null && !failed && <div className="sub">载入中…</div>}
      {items?.length === 0 && <div className="sub">还没有动态</div>}
      {items?.length > 0 && <ol className="lst g8">{items.map((it) => <Step key={it.id} it={it} />)}</ol>}
      {next && items?.length > 0 && <button type="button" className="u-btn sm" disabled={busy} onClick={() => load(next)}>更早的动态</button>}
    </details>
  );
}
