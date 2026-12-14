import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";

// 五期 A70 严格保护交付件页（示意 26）：起草依据只有客户书面同意后的去标识摘要卡 S-xx，只读；
// 上传、撤下摘要卡和登记同意在项目驾驶舱（StrictCards）。不显示客户原文，正文只写占位符。
export default function StrictBasis({ code, tick }) {
  const [consents, setConsents] = useState(null);
  const [cards, setCards] = useState(null);

  useEffect(() => {
    api.consents(code).then(setConsents).catch(() => setConsents([]));
    api.summaryCards(code).then(setCards).catch(() => setCards([]));
  }, [code, tick]);

  if (!consents || !cards) return null;
  const consent = consents.find((c) => !c.revoked);
  const live = cards.filter((c) => !c.withdrawn);
  const cockpit = <Link to={`/project/${encodeURIComponent(code)}`}>项目驾驶舱</Link>;

  return (
    <section className="pnl pad" aria-label="起草依据 · 摘要卡">
      <div className="sb"><span className="cap">起草依据 · 摘要卡</span><span className="mono">{live.length} 张</span></div>
      {!consent ? <div className="note-amber">没有有效的客户书面同意：交付件不能写入、交付链不能运行。请到{cockpit}登记同意。</div>
        : live.length === 0 ? <div className="note-amber">还没有摘要卡：在现场用现场工具填写、自检、加密导出，再到{cockpit}上传。</div>
        : <div className="sub">客户同意 {consent.doc_ref}（{consent.signed_on}）。正文引用写 [S-xx]，上传或撤下在{cockpit}。</div>}
      {live.length > 0 && (
        <ul className="lst">
          {live.map((c) => (
            <li key={c.code}>
              <span className="mono">{c.code}</span> {c.item}{c.magnitude ? <span className="sub"> · {c.magnitude}</span> : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
