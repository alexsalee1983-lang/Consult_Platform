// 六期 A184（issue 1425，走查 BS08）：错误边界。根级包住整个应用，路由级包住页面区（左栏与顶栏不受影响）。
// 子组件渲染出错时显示中文兜底与“重试 / 回首页”，不白屏；同时上报（只带类型、组件名、消息哈希、路由模板）。
import { Component } from "react";
import { api } from "../api.js";
import { componentFromStack, errorReport, makeReporter } from "../resilience.js";

export const report = makeReporter((body) => api.reportClientError(body));

export function reportError(kind, error, component = "") {
  const path = typeof window !== "undefined" ? window.location.pathname : "/";
  return report(errorReport(kind, error, component, path));
}

// 全局兜底：未捕获异常与未处理的 Promise 拒绝也上报（不弹提示，页面照常）
export function installGlobalErrorReporting(target = window) {
  const onError = (e) => reportError("error", e.error || e.message);
  const onRejection = (e) => reportError("rejection", e.reason);
  target.addEventListener("error", onError);
  target.addEventListener("unhandledrejection", onRejection);
  return () => { target.removeEventListener("error", onError); target.removeEventListener("unhandledrejection", onRejection); };
}

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    reportError("render", error, this.props.name || componentFromStack(info?.componentStack));
  }

  // 路由级：换了页面（resetKey 变）自动恢复
  componentDidUpdate(prev) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    const home = () => { window.location.assign("/"); };
    return (
      <section className="pnl pad col g8" role="alert" aria-label="页面出错">
        <h2 className="h2">{this.props.root ? "平台出错了" : "这一页出错了"}</h2>
        <p className="sub">已自动记录（不含页面内容）。可以先重试；还不行就回首页，其他页面不受影响。编辑中的普通档内容已在本机暂存，回来会提示恢复。</p>
        <div className="row">
          <button type="button" className="u-btn pri" onClick={() => this.setState({ error: null })}>重试</button>
          <button type="button" className="u-btn" onClick={home}>回首页</button>
        </div>
      </section>
    );
  }
}
