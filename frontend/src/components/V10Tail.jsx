// issue 2035（v10 对齐第 4 步后半，核对表第 20～28 页）：工序页后半与交付设置共用的小件。
// NeedLinks：60-v10 页头前置按钮（方案会回流、制度包定稿等），点了去前置工序页；按 A163 统一用 RelLink 胶囊（“→ 文字”）；
// PackReview：方案材料页的工作台右栏（评论与批注 / 依据 / 版本 / 评审签署链）+ 导出编辑 / 定稿，数据全部取已有接口；
// DonutCard：交付设置三页英雄区的“与默认不同 / 用客户模板”环。颜色只用 theme.css 令牌。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useFinal } from "../bench/useFinal.js";
import { selfCheckWhy, signChain } from "../bench/workbench.js";
import { fmtTime, serverNow } from "../localDate.js";
import { Legend, Ring } from "./charts.jsx";
import { askConfirm } from "./ConfirmDialog.jsx";
import { Drawer, RelLink, StatusChip } from "./kit.jsx";
import ImportPanel from "./ImportPanel.jsx";
import { ReviewPane } from "./Workbench.jsx";

export function NeedLinks({ code, items }) {
  return (
    <div className="row g8 wrap mb8" aria-label="前置">
      <span className="cap">前置</span>
      {items.map(([label, seg]) => (
        <RelLink key={seg} to={`/project/${encodeURIComponent(code)}/${seg}`}>{label}</RelLink>
      ))}
    </div>
  );
}

function useGet(fn, deps) {
  const [v, setV] = useState(null);
  useEffect(() => {
    let live = true;
    Promise.resolve().then(fn).then((x) => { if (live) setV(x); }).catch(() => { if (live) setV(null); });
    return () => { live = false; };
  }, deps);   // eslint-disable-line react-hooks/exhaustive-deps
  return v;
}

const ACT = { submit: "提交签署", sign: "签署", return: "退回", resign: "补签" };

export function PackReview({ p, dcode, title, onExport }) {
  const code = p.code;
  const [tick, setTick] = useState(0);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const d = useGet(() => api.deliverable(code, dcode), [code, dcode, tick]);
  const so = useGet(() => api.signoff(code, dcode), [code, dcode, tick]);
  const cm = useGet(() => api.comments(code, dcode), [code, dcode]);
  const members = useGet(() => api.members(code), [code]);
  const fin = useFinal(code, dcode);
  const chain = signChain(Array.isArray(members) ? members : [], { depth: p.depth, drafter: "Agent" });
  const t = d?.totals || {};
  const review = {
    comments: (cm?.items || []).slice(0, 6).map((x) => ({ who: x.source_name || "评审", text: `${x.seq != null ? `第 ${x.seq} 章 · ` : ""}${x.text}` })),
    basis: d ? [{ label: `证据引用 ${t.evidence || 0} 处` }, { label: `知识条目 ${t.knowledge || 0} 处` }, { label: `推断 ${t.inferred || 0} 处` }] : [],
    versions: [
      ...(d ? [{ v: `当前 · 修订 ${d.revision}`, note: `${d.updated_by || "—"} ${fmtTime(d.updated_at, { short: true })}` }] : []),
      ...(so?.history || []).slice(-3).reverse().map((h) => ({ v: `${ACT[h.action] || h.action} · 修订 ${h.revision} · ${fmtTime(h.created_at, { short: true })}`, note: h.actor })),
    ],
  };
  const signed = (so?.status || d?.status) === "signed";
  const pendingReview = fin.level === "review" && fin.pending > 0;
  const scWhy = selfCheckWhy(fin.selfCheck);   // issue 2477：定稿前置“草稿通过自检”
  const exp = async () => {
    setMsg("");
    try { await onExport(); setMsg("已导出（带隐藏编号，页脚锁定资质边界声明）；改完回“导入刷新”"); } catch (e) { setMsg(e?.message || "导出失败"); }
  };
  const finalize = useCallback(async () => {
    if (!(await askConfirm({ title: `定稿「${title}」？`, risk: "定稿后只读，进入评审签署链（起草 → 复核 → 签署）。", okText: "定稿" }))) return;
    setBusy(true); setMsg("");
    try { await fin.finalize(); setMsg("已定稿，进入评审签署链"); setTick((x) => x + 1); } catch (e) { setMsg(e?.message || "定稿失败"); } finally { setBusy(false); }
  }, [fin, title]);
  return (
    <section className="pnl pad mt8" aria-label={`工作台 · ${title}`}>
      <div className="sb wrap">
        <h3 className="h3">{title} · 审阅</h3>
        <span className="row g8 wrap">
          <button type="button" className="u-btn sm" onClick={exp}>导出编辑</button>
          {signed ? <StatusChip tone="ok">已定稿</StatusChip> : (
            <button type="button" className="u-btn sm pri" disabled={busy || pendingReview || !d || !!scWhy}
              title={!d ? "还没读到起草稿" : pendingReview ? `还有 ${fin.pending} 段待审核` : scWhy || undefined} onClick={finalize}>定稿</button>
          )}
        </span>
      </div>
      {msg && <div className="sub mt6" role="status">{msg}</div>}
      <ReviewPane tab={{ review }} chain={chain} />
    </section>
  );
}

export function DonutCard({ parts, center, label, cap, children }) {
  return (
    <div className="pnl hero wrap mb8" aria-label={cap}>
      <Ring parts={parts} center={center} label={label} />
      <div className="f1">
        <div className="cap">{cap}</div>
        <Legend parts={parts} />
        {children}
      </div>
    </div>
  );
}

// 收尾 · 验收（60-v10 p59-wrapup）：合同验收条款逐条对照（自动）——取 acceptance-check 已有接口（合同要点卡拆条 × 平台证据），
// 不判“合格”，缺什么逐条列出；两张图：对照满足环、处置倒计时环（验收日 → 保留期到期，按告知书保存期限）。
const DAY = 86400000;
export function AcceptMap({ p, now = serverNow() }) {
  const [t, setT] = useState(undefined);
  const [up, setUp] = useState(false);
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.acceptanceCheck(p.code)).then((x) => { if (live) setT(x); }).catch(() => { if (live) setT(null); });
    return () => { live = false; };
  }, [p.code]);
  const rows = t ? [...(t.deliverables || []).map((r, i) => ["交付件", i, r]), ...(t.criteria || []).map((r, i) => ["验收标准", i, r])] : [];
  const ok = rows.filter(([, , r]) => r.ok).length;
  const parts = [{ label: "满足", value: ok, color: "var(--ok)" }, { label: "待补", value: rows.length - ok, color: "var(--amber)" }];
  const from = p.accepted_on ? new Date(p.accepted_on) : null;
  const due = p.deletion_due_on ? new Date(p.deletion_due_on) : null;
  const left = due ? Math.max(0, Math.ceil((due - now) / DAY)) : 0;
  const span = from && due ? Math.max(1, Math.ceil((due - from) / DAY)) : 0;
  const cd = span ? [{ label: "已过", value: span - left, color: "var(--s3)" }, { label: "剩余天数", value: left, color: "var(--cyan)" }]
    : [{ label: "验收后起算", value: 1, color: "var(--s3)" }];
  return (
    <section className="col g8 mb8" aria-label="收尾 · 验收">
      <div className="pnl hero wrap">
        <Ring parts={parts} center={`${ok}/${rows.length}`} label={`合同验收条款对照 · 满足 ${ok} / ${rows.length}`} />
        <div className="f1"><div className="cap">合同验收条款对照</div><Legend parts={parts} /></div>
        <Ring parts={cd} center={due ? left : "—"} label={due ? `处置倒计时 · 剩 ${left} 天` : "处置倒计时 · 验收后起算"} />
        <div className="f1">
          <div className="cap">处置倒计时</div>
          <div className="sub mt6">{due ? `按告知书保存期限，保留期到 ${p.deletion_due_on}，到期前提醒项目经理发起处置。` : "验收单签回（关口 ③）登记验收日后，按告知书保存期限起算。"}</div>
        </div>
      </div>
      <div className="pnl pad">
        <div className="sb wrap"><h3 className="h3">合同验收条款逐条对照（自动）</h3><span className="sub">按合同要点卡拆条，逐条对平台证据；不判合格</span></div>
        {t === undefined ? <div className="sub">读取对照表…</div> : t === null ? <div className="sub">对照表没读到，稍后刷新。</div> : (
          <div className="tbl-wrap">
            <table className="u-tbl" aria-label="合同验收条款对照">
              <thead><tr><th>合同条款</th><th>要求</th><th>对应</th><th>状态</th></tr></thead>
              <tbody>{rows.length ? rows.map(([kind, i, r]) => (
                <tr key={`${kind}-${r.key}`}>
                  <td>{kind} {i + 1}</td><td>{r.text}</td>
                  <td className="sub">{[...(r.platform || []), ...(r.evidence || [])].join("、") || "—"}</td>
                  <td>{r.ok ? <StatusChip tone="ok">满足</StatusChip> : <StatusChip tone="warn">{(r.missing || []).join("、") || "待补"}</StatusChip>}</td>
                </tr>
              )) : <tr><td colSpan={4} className="sub">合同要点卡还没写交付件清单与验收标准</td></tr>}</tbody>
            </table>
          </div>
        )}
        <div className="row g8 mt8">
          <button type="button" className="u-btn sm" onClick={() => setUp(true)}>上传签回件</button>
          <span className="sub">签回件先过机密级检测，按隐藏编号对位；验收单签回即关口 ③。</span>
        </div>
      </div>
      {up && <Drawer title="上传签回件" onClose={() => setUp(false)}><ImportPanel code={p.code} /></Drawer>}
    </section>
  );
}
