import { Link, useNavigate } from "react-router";
import { kbLineLink, kbLineRate } from "../kbWritable.js";

// 六期 A91：项目页一行（我的项目卡片、驾驶舱共用，54-v4）——知识可写率小条 + n 章不能写 · 客户资料 n 项未到，分开显示。
// 只用本项目一行（GET /api/projects/{code}/kb-line），不显示其他项目与知识侧槽位明细。
// inCard：卡片本身是链接，里面不能再套 <a>，改用 role=link 的元素跳转。
export default function KbLine({ line, inCard = false }) {
  const nav = useNavigate();
  if (!line) return null;
  const to = kbLineLink(line);
  const rate = kbLineRate(line);
  const tip = "知识按本项目产品、行业、地域对账（点开到健康总览对应格子）；客户资料是待客户补证的事实";
  const body = (
    <>
      {rate ? rate.text : "知识：需求未定义"}
      {line.defined && line.knowledge_blocked > 0 && <> <span className="u-chip c-r">{line.knowledge_blocked} 章不能写</span></>}
    </>
  );
  const go = (e) => { e.preventDefault(); e.stopPropagation(); nav(to); };
  return (
    <span aria-label="知识可写" className="row" style={{ gap: 8, flexWrap: "wrap", display: "inline-flex", alignItems: "center" }}>
      {rate && (
        <span className="bar" role="meter" aria-label="知识可写率" aria-valuemin={0} aria-valuemax={100} aria-valuenow={rate.pct}
          style={{ width: 64, display: "inline-block" }}>
          <i style={{ width: `${rate.pct}%`, background: rate.color }} />
        </span>
      )}
      {inCard
        ? <span role="link" tabIndex={0} data-to={to} title={tip} style={{ color: "var(--tx2)", cursor: "pointer" }}
          onClick={go} onKeyDown={(e) => { if (e.key === "Enter") go(e); }}>{body}</span>
        : <Link to={to} title={tip}>{body}</Link>}
      <span className="sub">· 客户资料：{line.client_missing} 项未到</span>
    </span>
  );
}
