import { useCallback, useEffect, useState } from "react";
import RelLink from "./RelLink.jsx";
import { api } from "../api.js";
import { offerUndo } from "../undo.js";

// 六期 A167：客户关键人（54-v4 设置 › 团队与转交；驾驶舱只读并链到这里）。
// 项目经理：可新增，联系方式、角色可改（改后“已留痕 v+1”）；已在签回文件的人不能删、不能改名，只能标离任 / 换人；
// 授权书签字人姓名只能经变更登记改。普通成员只看，没有编辑控件。
const EMPTY = { name: "", role: "", contact: "", attitude: "", last_contact: "" };
// issue 1353：54-v4 驾驶舱 ⑥ 表头的“态度 / 关注”“上次接触”两列（迁移 0097），规则同联系方式：在任可改，改后留痕。
const EXTRA = [["attitude", "态度 / 关注"], ["last_contact", "上次接触"]];

function Inp({ label, value, onChange, disabled }) {
  return (
    <label className="field">
      <span className="sr">{label}</span>
      <input value={value} maxLength={64} disabled={disabled} placeholder={label} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

export default function KeyPersons({ code }) {
  const [d, setD] = useState(null);
  const [draft, setDraft] = useState({});
  const [adding, setAdding] = useState(EMPTY);
  const [swap, setSwap] = useState(null);   // { id, name }：正在标离任 / 换人的那一行
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [gone, setGone] = useState([]);   // issue 1731：点了删除、10 秒撤销期内先藏起来，到期才真删
  const load = useCallback(() => api.keyPersons(code).then(setD).catch((e) => setError(e.message)), [code]);
  useEffect(() => { load(); }, [load]);

  async function run(fn, done) {
    setBusy(true); setError(""); setMsg("");
    try {
      const r = await fn();
      setMsg(done(r));
      await load();
      return true;
    } catch (e) {
      setError(e.message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  // 单条删除（总成 v3.5 附录 F.4）：先藏起这一行，底部撤销条 10 秒到期才真删；撤销 = 不删
  function remove(k) {
    setGone((g) => [...g, k.id]);
    offerUndo({
      text: `已删除关键人 ${k.name}`,
      undo: () => setGone((g) => g.filter((x) => x !== k.id)),
      commit: async () => { await run(() => api.deleteKeyPerson(code, k.id), () => "已删除"); setGone((g) => g.filter((x) => x !== k.id)); },
    });
  }
  const val = (k, f) => draft[k.id]?.[f] ?? k[f];
  const set = (k, f, v) => setDraft((x) => ({ ...x, [k.id]: { ...x[k.id], [f]: v } }));
  async function save(k) {
    const changes = Object.fromEntries(Object.entries(draft[k.id] || {}).filter(([f, v]) => v !== k[f]));
    if (!Object.keys(changes).length) return;
    if (await run(() => api.editKeyPerson(code, k.id, changes), (r) => `已留痕 v${r.version}`))
      setDraft((x) => ({ ...x, [k.id]: undefined }));
  }

  const pm = d?.manager;
  const changeLink = <RelLink to={`/project/${encodeURIComponent(code)}/change`}>去变更登记册</RelLink>;
  return (
    <section className="pnl pad" aria-label="客户关键人">
      <div className="sb">
        <h2 className="h2">客户关键人</h2>
        <span className="sub">只在这里维护；驾驶舱只读。已在签回文件里的人不能删、不能改名，只能标离任 / 换人</span>
      </div>
      {d && d.persons.length === 0 && <div className="sub">还没有登记客户关键人。</div>}
      {d && d.persons.length > 0 && (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>角色</th><th>姓名</th><th>联系方式</th>{EXTRA.map(([f, l]) => <th key={f}>{l}</th>)}<th>状态</th><th>能怎么改</th></tr></thead>
            <tbody>
              {d.persons.filter((k) => !gone.includes(k.id)).map((k) => {
                const edit = pm && k.can_edit;
                return (
                  <tr key={k.id}>
                    <td>{edit ? <Inp label="角色" value={val(k, "role")} disabled={busy} onChange={(v) => set(k, "role", v)} /> : k.role}</td>
                    <td>
                      {edit && k.can_rename
                        ? <Inp label="姓名" value={val(k, "name")} disabled={busy} onChange={(v) => set(k, "name", v)} />
                        : k.name}
                      {k.signer && <span className="u-chip c-n ml6">授权书签字人</span>}
                      {k.signed && !k.signer && <span className="u-chip c-n ml6">已在签回文件</span>}
                    </td>
                    <td>{edit ? <Inp label="联系方式" value={val(k, "contact")} disabled={busy} onChange={(v) => set(k, "contact", v)} /> : k.contact}</td>
                    {EXTRA.map(([f, l]) => (
                      <td key={f}>{edit ? <Inp label={l} value={val(k, f) ?? ""} disabled={busy} onChange={(v) => set(k, f, v)} /> : (k[f] || "—")}</td>
                    ))}
                    <td><span className={`u-chip ${k.status === "active" ? "c-g" : "c-n"}`}>{k.status_name}</span></td>
                    <td>
                      <span className="sub">{k.rule}</span>
                      {k.signer && k.status === "active" && <span className="ml6">{changeLink}</span>}
                      {edit && (
                        <span className="row g4">
                          <button type="button" className="u-btn sm" disabled={busy} onClick={() => save(k)}>保存</button>
                          {!k.signed && !k.signer && (
                            <button type="button" className="u-btn sm" disabled={busy}
                              onClick={() => run(() => api.editKeyPerson(code, k.id, { signed: true }), () => "已标记：已在签回文件")}>
                              标记已签回</button>
                          )}
                          {k.can_delete && (
                            <button type="button" className="u-btn sm" disabled={busy}
                              onClick={() => remove(k)}>删除</button>
                          )}
                          {k.can_leave && k.signed && (
                            <button type="button" className="u-btn sm" disabled={busy} onClick={() => setSwap({ id: k.id, name: "" })}>
                              标离任 / 换人</button>
                          )}
                        </span>
                      )}
                      {swap?.id === k.id && (
                        <span className="row g4" aria-label="标离任或换人">
                          <Inp label="接任人姓名（不填只标离任）" value={swap.name} disabled={busy}
                            onChange={(v) => setSwap({ ...swap, name: v })} />
                          <button type="button" className="u-btn sm" disabled={busy} onClick={async () => {
                            const name = swap.name.trim();
                            if (await run(() => api.leaveKeyPerson(code, k.id, name ? { name } : null),
                              () => (name ? "已换人：原人标离任，新人待补签" : "已标离任"))) setSwap(null);
                          }}>确认</button>
                          <button type="button" className="u-btn sm" disabled={busy} onClick={() => setSwap(null)}>取消</button>
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {pm && (
        <div className="row mt8 g4" aria-label="新增关键人">
          {[["role", "角色"], ["name", "姓名"], ["contact", "联系方式"], ...EXTRA].map(([f, l]) => (
            <Inp key={f} label={l} value={adding[f]} disabled={busy}
              onChange={(v) => setAdding((a) => ({ ...a, [f]: v }))} />
          ))}
          <button type="button" className="u-btn sm" disabled={busy || !adding.name.trim()} onClick={async () => {
            if (await run(() => api.addKeyPerson(code, adding), () => "已新增，已留痕")) setAdding(EMPTY);
          }}>＋ 新增关键人</button>
        </div>
      )}
      {d && !pm && <div className="sub">客户关键人由本项目的项目经理维护。</div>}
      {msg && <div className="ok-msg" role="status">{msg}</div>}
      {error && <div className="err" role="alert">{error}</div>}
    </section>
  );
}
