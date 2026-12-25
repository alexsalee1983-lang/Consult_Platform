import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { isCancelled, NET_EVENT, withSignal } from "../api.js";

// 六期 A159：全站加载态只用这里；inline 用在行内、表格格子、抽屉里，what 写“编辑器”“对照”等前缀
export const LOADING_TEXT = "加载中……";
// issue 1835（F.2 出错态）：传 onRetry 时主接口出错改出“{what}：这部分没取到 · 重试”，不再只给“加载失败”
export function Loading({ error, inline, what = "", onRetry }) {
  if (error && onRetry) return <LoadFail what={what} onRetry={onRetry} />;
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

// issue 2194（总成 2.7）：乐观更新失败回滚后的一行提示“没保存上 · 原因 · 重试”；msg 用 speed.js optimistic() 返回的 message
export function SaveFail({ msg, onRetry }) {
  if (!msg) return null;
  return (
    <div className="err sub mt6" role="alert">
      {msg}{onRetry && <>{" · "}<button type="button" className="u-btn sm" onClick={onRetry}>重试</button></>}
    </div>
  );
}

// 取数小工具：load(键, 承诺, 设值)；成功清掉该键的失败标记，失败只记标记（页面状态保持“未取到”），由 LoadFail 提示重试
// issue 1426（A185 BS03）：p 可以是承诺，也可以是 () => api.xxx(...)；后者在组件卸载（换页）时取消在飞请求。
// 卸载后回来的结果一律丢弃，取消不算失败。
export function useFails() {
  const [bad, setBad] = useState({});
  const ctl = useRef(null);
  if (!ctl.current) ctl.current = new AbortController();
  useEffect(() => {
    if (ctl.current.signal.aborted) ctl.current = new AbortController();
    const c = ctl.current;
    return () => c.abort();
  }, []);
  const mark = useCallback((k, v) => setBad((o) => (!!o[k] === v ? o : { ...o, [k]: v })), []);
  const load = useCallback((k, p, set) => {
    const { signal } = ctl.current;
    const run = typeof p === "function" ? withSignal(signal, p) : p;
    return run.then((v) => { if (!signal.aborted) { mark(k, false); set(v); } },
      (e) => { if (!signal.aborted && !isCancelled(e)) mark(k, true); });
  }, [mark]);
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

// issue 1426（A185 BS09）：断网/恢复中文提示条。浏览器 offline 事件，或接口连续 2 次连不上（含网关 502～504）即显示；
// 恢复后显示“已恢复”几秒再收起。各页的“没取到，重试”照旧，这条只告诉人是网络的问题。
export const NET_DOWN_TEXT = "连接中断：网络或平台服务暂时不通，恢复后点各处的“重试”即可，已填的内容不会丢";
export const NET_UP_TEXT = "连接已恢复";
export function NetBanner({ upMs = 4000 }) {
  const [st, setSt] = useState("ok");   // ok | down | up
  useEffect(() => {
    let fails = 0, timer = null;
    const down = () => { clearTimeout(timer); setSt("down"); };
    const up = () => setSt((s) => {
      if (s !== "down") return s;
      clearTimeout(timer);
      timer = setTimeout(() => setSt("ok"), upMs);
      return "up";
    });
    const onNet = (e) => {
      if (e.detail?.ok) { fails = 0; up(); } else if (++fails >= 2) down();
    };
    const onOnline = () => { fails = 0; up(); };
    window.addEventListener(NET_EVENT, onNet);
    window.addEventListener("offline", down);
    window.addEventListener("online", onOnline);
    if (globalThis.navigator?.onLine === false) down();
    return () => {
      clearTimeout(timer);
      window.removeEventListener(NET_EVENT, onNet);
      window.removeEventListener("offline", down);
      window.removeEventListener("online", onOnline);
    };
  }, [upMs]);
  if (st === "down") return <div className="pnl pad err" role="alert">{NET_DOWN_TEXT}</div>;
  if (st === "up") return <div className="pnl pad ok-msg" role="status">{NET_UP_TEXT}</div>;
  return null;
}
