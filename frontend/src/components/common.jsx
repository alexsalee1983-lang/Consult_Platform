import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { PHASES } from "../api.js";

export function PhaseBar({ phase }) {
  return (
    <div aria-label={`阶段：${PHASES[phase]}`} style={{ display: "flex", gap: 3 }}>
      {PHASES.map((name, i) => (
        <i key={name} title={name} style={{ flex: 1, height: 4, borderRadius: "var(--r-1)",
          background: i < phase ? "var(--ok)" : i === phase ? "var(--amber)" : "var(--s3)" }} />
      ))}
    </div>
  );
}

// 六期 A159：全站加载态只用这里；inline 用在行内、表格格子、抽屉里，what 写“编辑器”“对照”等前缀
export const LOADING_TEXT = "加载中……";
export function Loading({ error, inline, what = "" }) {
  if (error) return <div className="pnl pad err">加载失败：{error.message || String(error)}</div>;
  if (inline) return <span className="sub">{what}{LOADING_TEXT}</span>;
  return <div className="pnl pad sub">{what}{LOADING_TEXT}</div>;
}


// 六期 A157（走查 CX28）：区分“空”与“取数失败”。失败时在对应卡片显示一行“这部分没取到，重试”，不再回退成空列表。
export function LoadFail({ what = "", onRetry }) {
  return (
    <div className="pnl pad err" role="alert">
      {what ? `${what}：` : ""}这部分没取到{" "}
      {onRetry && <button type="button" className="u-btn sm" onClick={onRetry}>重试</button>}
    </div>
  );
}

// 取数小工具：load(键, 承诺, 设值)；成功清掉该键的失败标记，失败只记标记（页面状态保持“未取到”），由 LoadFail 提示重试
export function useFails() {
  const [bad, setBad] = useState({});
  const mark = useCallback((k, v) => setBad((o) => (!!o[k] === v ? o : { ...o, [k]: v })), []);
  const load = useCallback((k, p, set) => p.then((v) => { mark(k, false); set(v); }, () => mark(k, true)), [mark]);
  return { bad, load };
}

// 项目页取项目失败：404（不存在或非成员，红线 6 两者同样返回 404）给“回我的项目”，并通知左栏退回全局导航；其他失败照常报错并给重试
export const PROJECT_GONE = "project-gone";
export function ProjectLoading({ code, error, onRetry }) {
  const gone = error?.status === 404;
  useEffect(() => {
    if (gone) window.dispatchEvent(new CustomEvent(PROJECT_GONE, { detail: code }));
  }, [gone, code]);
  if (!error) return <Loading />;
  if (gone) {
    return (
      <div className="pnl pad" role="alert" aria-label="项目不存在">
        项目不存在或你不是成员 · <Link to="/projects">回我的项目</Link>
      </div>
    );
  }
  return (
    <>
      <Loading error={error} />
      {onRetry && <div className="row"><button type="button" className="u-btn sm" onClick={onRetry}>重试</button></div>}
    </>
  );
}
