import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { Navigate, useLocation } from "react-router";
import { hasBusinessRole, isAuditor, isSysAdmin, useAuth } from "../auth.jsx";
import { usePageTitle } from "../components/kit.jsx";
import { LogoMark, Wordmark } from "../components/Logo.jsx";

// 登录前想去的页面，新登录的账号有权限才回去，否则去首页（同一浏览器换了不同角色的账号时）
function allowed(path, user) {
  if (path.startsWith("/audit")) return isAuditor(user);
  if (path.startsWith("/admin")) return isSysAdmin(user);
  if (/^\/(projects|project\/|chat\/|kb\/)/.test(path)) return hasBusinessRole(user);
  return true;
}

// 六期 A179（设计稿 55-v3 B 页签）：登录页按品牌页重做——一句主标语、一行副标语、三个短标签；Logo 逐笔画出，
// 背后知识节点网络缓慢漂移、单点信标蓝光晕，表单获得焦点时卡片泛光。减少动效时不播任何动画，直接显示终态。
// 只换外观：表单字段、校验、CSRF、会话流程都不动。

// 系统设置了“减少动效”：组件加 still 类（theme.css 另有同名媒体查询兜底）
export function prefersReducedMotion() {
  return typeof window !== "undefined" && typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

// 知识节点网络：固定种子生成，每次一样；距离近的节点连线，越近越清楚
export function buildNet(count = 34, w = 1000, h = 680, near = 160) {
  let seed = 7;
  const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const nodes = Array.from({ length: count }, (_, i) => ({ x: +(rnd() * w).toFixed(1), y: +(rnd() * h).toFixed(1), hi: i % 6 === 0 }));
  const lines = [];
  for (let a = 0; a < count; a++) {
    for (let b = a + 1; b < count; b++) {
      const d = Math.hypot(nodes[a].x - nodes[b].x, nodes[a].y - nodes[b].y);
      if (d < near) lines.push({ a, b, o: +((1 - d / near) * 0.5).toFixed(2) });
    }
  }
  return { nodes, lines, w, h };
}

const TAGS = [
  { k: "依据可追溯", d: <path d="M12 6.5C10 5 7.5 4.5 4.5 4.8v13.5c3-.3 5.5.2 7.5 1.7 2-1.5 4.5-2 7.5-1.7V4.8c-3-.3-5.5.2-7.5 1.7zM12 6.5V20" /> },
  { k: "顾问把关", d: <><circle cx="8" cy="9" r="3" /><circle cx="17" cy="10" r="2.4" /><path d="M3 19c.8-3 2.8-4.6 5-4.6s4.2 1.6 5 4.6M14.5 15.2c.8-.5 1.6-.7 2.5-.7 2 0 3.4 1.4 4 4" /></> },
  { k: "资料不出内网", d: <><rect x="5" y="10.5" width="14" height="10" rx="2.5" /><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" /></> },
];

function Net({ net }) {
  // 两层各自缓慢漂移（CSS 动画），层内节点与连线一起动，不逐帧重算
  const layer = (odd) => (
    <g className={odd ? "net-l net-l2" : "net-l net-l1"}>
      {net.lines.filter((l) => (l.a % 2 === 1) === odd).map((l) => (
        <line key={`${l.a}-${l.b}`} x1={net.nodes[l.a].x} y1={net.nodes[l.a].y} x2={net.nodes[l.b].x} y2={net.nodes[l.b].y} opacity={l.o} />
      ))}
      {net.nodes.map((n, i) => (i % 2 === 1) === odd && (
        <circle key={i} className={n.hi ? "net-hi" : undefined} cx={n.x} cy={n.y} r={n.hi ? 2.6 : 1.8} />
      ))}
    </g>
  );
  return (
    <svg className="login-net" aria-hidden="true" viewBox={`0 0 ${net.w} ${net.h}`} preserveAspectRatio="xMidYMid slice">
      {layer(false)}{layer(true)}
    </svg>
  );
}

const ICO = { width: 15, height: 15, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round", strokeLinejoin: "round" };

export default function Login() {
  const { status, user, login } = useAuth();
  const location = useLocation();
  const [form, setForm] = useState({ username: "", password: "", totp: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // 试用机免动态码（决策记录 2026-12-03）：后端 /api/health 返回 login_totp_disabled 时不显示动态码输入框
  const [noTotp, setNoTotp] = useState(false);
  usePageTitle("登录");
  const [up, setUp] = useState(false);
  useEffect(() => {
    api.health().then((h) => { setNoTotp(!!h?.login_totp_disabled); setUp(h?.status === "ok"); }).catch(() => {});   // 可忽略：取不到健康状态时按“服务未就绪”显示、照常显示动态码框，登录本身会报真实错误
  }, []);
  const [still] = useState(prefersReducedMotion);
  const net = useMemo(() => buildNet(), []);

  // 只接受站内路径，防止跳转到外部地址
  const from = typeof location.state?.from === "string" && location.state.from.startsWith("/") &&
    !location.state.from.startsWith("//") ? location.state.from : "/";

  // 登录成功后 status 变为 authed，在这里跳转
  if (status === "authed") return <Navigate to={allowed(from, user) ? from : "/"} replace />;

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: k === "totp" ? e.target.value.replace(/\D/g, "").slice(0, 6) : e.target.value }));

  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await login(form.username.trim(), form.password, form.totp);
    } catch (err) {
      setError(err.message || "登录失败");
      setForm((f) => ({ ...f, password: "", totp: "" }));
    } finally {
      setBusy(false);
    }
  }

  const ready = form.username.trim() && form.password && (noTotp || form.totp.length === 6);

  return (
    <main className={still ? "login login-b still" : "login login-b"}>
      <Net net={net} />
      <section className="lg-l" aria-label="平台简介">
        <div className="lg-lock rise"><LogoMark size={37} anim={!still} /><Wordmark /></div>
        <h1 className="lg-h rise">让每一份咨询交付件都有据可依</h1>
        <p className="lg-sub rise">Agent 起草，顾问把关，判断回链条款原文。</p>
        <ul className="lg-tags" aria-label="平台特点">
          {TAGS.map((t) => <li key={t.k} className="rise"><svg aria-hidden="true" {...ICO}>{t.d}</svg>{t.k}</li>)}
        </ul>
        <div className="lg-foot rise">
          {up && <span><i className="lg-pulse" aria-hidden="true" />平台运行正常</span>}
          <span>所有操作留审计</span>
        </div>
      </section>

      <form className="lg-card rise" onSubmit={submit} aria-labelledby="login-title">
        <h2 id="login-title" className="h1">登录</h2>
        <div className="sub">使用公司分配的平台账号</div>

        <label className="field">
          <span>账号</span>
          <input autoComplete="username" value={form.username} onChange={set("username")} autoFocus required />
        </label>
        <label className="field">
          <span>口令</span>
          <input type="password" autoComplete="current-password" value={form.password} onChange={set("password")} required />
        </label>
        {!noTotp && <label className="field">
          <span>动态码（认证器中的 6 位数字）</span>
          <input className="mono" inputMode="numeric" autoComplete="one-time-code" value={form.totp} onChange={set("totp")}
            pattern="\d{6}" maxLength={6} required />
        </label>}

        {error && <div className="err" role="alert">{error}</div>}

        <button className="lg-btn" type="submit" disabled={busy || !ready}>
          {busy ? "正在登录……" : "登录"}
        </button>
        <div className="sub">
          {noTotp ? "试用环境已关闭动态码，只需账号和口令。" : "过渡期使用本地账号 + 动态码，接入公司统一认证后改为单点登录。"}连续 5 次失败会临时锁定，30 分钟无操作自动退出。忘记口令请联系管理员。
        </div>
        <div className="lg-legal">本平台仅供公司安全咨询团队内部使用。平台输出为差距分析、符合性初判与整改建议，不构成任何资质结论。客户资料按项目档位处理，详见告知条款。</div>
      </form>
    </main>
  );
}
