// 总成附录 F.7 代理期（请假代理，v3.5 默认，issue 1768）：个人设置里设起止日 + 代理人（下拉只列同项目成员）。
// 期间本人的卡同时出现在代理人“我的任务”并标“代 〈本人〉”；签署不可代理——签署人请假由项目经理在团队表换签署人。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { bjToday } from "../fmt.js";
import { proxyError } from "../proxy.js";
import { LoadFail } from "./common.jsx";

const EMPTY = { start: "", end: "", proxy: "" };

export default function ProxyPeriod() {
  const [data, setData] = useState(null);
  const [fail, setFail] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => {
    setFail(false);
    api.myProxy().then((d) => {
      setData(d);
      const p = d?.mine;
      setForm(p ? { start: p.start, end: p.end, proxy: p.proxy } : EMPTY);
    }).catch(() => setFail(true));
  };
  useEffect(load, []);
  if (fail) return <LoadFail what="代理期" onRetry={load} />;
  if (!data) return <div className="sub" role="status">代理期读取中…</div>;
  const cands = data.candidates || [];
  const today = bjToday();
  const err = proxyError(form, cands, today);
  const set = (k, v) => { setForm({ ...form, [k]: v }); setMsg(""); };
  const run = async (fn, ok) => {
    setBusy(true);
    setMsg("保存中…");
    try { await fn(); setMsg(ok); load(); } catch (e) { setMsg(e.message || "保存失败"); } finally { setBusy(false); }
  };
  const save = () => run(() => api.saveProxy({ proxy: form.proxy, start: form.start, end: form.end }), "已保存");
  const clear = () => run(() => api.clearProxy(), "已取消代理期");
  const cur = data.mine;
  const covering = data.covering || [];
  return (
    <fieldset aria-label="代理期" className="fs0 col g6">
      <legend className="tx">代理期（请假）</legend>
      <span className="sub">
        {cur ? `当前：${cur.start}～${cur.end} 由 ${cur.proxy_name} 代理${cur.active ? "（生效中）" : ""}` : "未设代理期"}
      </span>
      {cands.length === 0 ? (
        <span className="sub">你还没有同项目的其他成员，暂不能设代理人</span>
      ) : (
        <div className="row g6">
          <label htmlFor="px-start">开始</label>
          <input id="px-start" className="inp sm" type="date" min={today} value={form.start} onChange={(e) => set("start", e.target.value)} />
          <label htmlFor="px-end">结束</label>
          <input id="px-end" className="inp sm" type="date" min={form.start || today} value={form.end} onChange={(e) => set("end", e.target.value)} />
          <label htmlFor="px-who">代理人</label>
          <select id="px-who" className="sm" value={form.proxy} onChange={(e) => set("proxy", e.target.value)}>
            <option value="">选同项目成员</option>
            {cands.map((c) => <option key={c.user} value={c.user}>{c.name}</option>)}
          </select>
          <button type="button" className="u-btn pri sm" disabled={busy || Boolean(err)} title={err || undefined} onClick={save}>保存</button>
          {cur && <button type="button" className="u-btn sm" disabled={busy} onClick={clear}>取消代理期</button>}
        </div>
      )}
      <span className="sub">期间你的卡同时进代理人“我的任务”，标“代 〈你〉”，代理动作审计记“代理”；签署不可代理，签署人请假由项目经理在团队表换签署人</span>
      {covering.length > 0 && (
        <span className="sub">你正代理：{covering.map((c) => `${c.name}（${c.start}～${c.end}）`).join("、")}</span>
      )}
      {msg && <span className="sub" role="status">{msg}</span>}
    </fieldset>
  );
}
