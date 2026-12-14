// 六期 A184（issue 1425，走查 BS01）：会话过期不再整页跳登录页。弹层重新登录，页面不卸载、编辑内容还在；
// 登录成功后由 api.js 重放刚才失败的请求。账号锁定为当前账号（换人请退出登录）。
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";

export default function ReloginDialog({ username, onLogin, onQuit }) {
  const [form, setForm] = useState({ password: "", totp: "" });
  const [noTotp, setNoTotp] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    const d = ref.current;
    if (d && typeof d.showModal === "function" && !d.open) d.showModal();
    api.health().then((h) => setNoTotp(!!h?.login_totp_disabled)).catch(() => {});   // 可忽略：取不到登录配置时按需要动态码处理
  }, []);
  const ready = form.password && (noTotp || form.totp.length === 6);
  async function submit(e) {
    e.preventDefault();
    if (busy || !ready) return;
    setBusy(true);
    setError("");
    try {
      await onLogin(username, form.password, form.totp);
    } catch (err) {
      setError(err.message || "登录失败");
      setForm({ password: "", totp: "" });
    } finally {
      setBusy(false);
    }
  }
  return (
    <dialog ref={ref} open className="confirm-dlg pnl pad" aria-label="重新登录" onCancel={(e) => e.preventDefault()}>
      <form className="col g8" onSubmit={submit}>
        <h2 className="h2">登录已过期，请重新登录</h2>
        <p className="sub">页面和正在编辑的内容都还在，登录后会继续刚才的操作。</p>
        <label className="field">
          <span>账号</span>
          <input value={username} readOnly autoComplete="username" />
        </label>
        <label className="field">
          <span>口令</span>
          <input type="password" autoComplete="current-password" value={form.password} autoFocus
            onChange={(e) => setForm((f) => ({ ...f, password: e.target.value }))} />
        </label>
        {!noTotp && <label className="field">
          <span>动态码（认证器中的 6 位数字）</span>
          <input className="mono" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={form.totp}
            onChange={(e) => setForm((f) => ({ ...f, totp: e.target.value.replace(/\D/g, "").slice(0, 6) }))} />
        </label>}
        {error && <div className="err" role="alert">{error}</div>}
        <div className="row je">
          <button type="button" className="u-btn" disabled={busy} onClick={onQuit}>退出登录</button>
          <button type="submit" className="u-btn pri" disabled={busy || !ready}>{busy ? "正在登录……" : "登录并继续"}</button>
        </div>
      </form>
    </dialog>
  );
}
