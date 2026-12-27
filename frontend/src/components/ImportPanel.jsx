// 六期 A210（#1497）：统一导入面板——页头“导入”和回收页投放区共用同一个面板，不留两套入口。
// 拖入文件 → 平台先整份过机密级检测 → 读隐藏编号判类型：材料编辑稿出逐处变更（ImportDiff，逐处接受后写回），
// 交给客户的 Excel 按隐藏编号对上并指明去哪一页写回，别的项目导出的拒收并说明原因；
// 没有编号的进“未对位”，顾问手选类型——选“资料”的归入资料台账（走资料回流的导入回收）；
// Agent 按日期、部门、内容自动归类待 #1492 接入。
// issue 1789：现场调研场次的离线记录表（隐藏场次编号）也在这里逐处接受后写回，写回后场次变“待收尾”、收尾三块预填。
// #1846：书面追问表（隐藏追问编号）逐条接受后追问闭合；签回件按隐藏编号 / 文件名认出类型，填签字日期后登记签字凭证，
// 认不出的在“未对位”选“签回件”并选凭证类型也直接登记。
import { useState } from "react";
import { api } from "../api.js";
import ImportDiff from "./ImportDiff.jsx";
import { Drawer, StatusChip } from "./kit.jsx";
import { bjToday } from "../localDate.js";
import { Steps } from "./StepHero.jsx";
import { delivName } from "../delivNames.js";

const PROOF_KINDS = [["scope", "范围确认单"], ["acceptance", "验收单"], ["disposal", "数据处置确认书"]];

// 签回件登记：签字日期（默认今天）+ 页数（PDF 自动读，其余默认 1 页）
function SignForm({ label, busy, onSign }) {
  const [day, setDay] = useState(bjToday());
  const [pages, setPages] = useState("");
  return (
    <div className="row g8 wrap mt6" aria-label={label}>
      <label className="sub">签字日期 <input type="date" className="sm" aria-label="签字日期" value={day} onChange={(e) => setDay(e.target.value)} /></label>
      <label className="sub">页数 <input type="number" min="1" className="sm" aria-label="页数" placeholder="PDF 自动读" value={pages} onChange={(e) => setPages(e.target.value)} /></label>
      <button type="button" className="u-btn pri sm" disabled={busy || !day} onClick={() => onSign({ signed_on: day, pages })}>登记签字凭证</button>
    </div>
  );
}

const errText = (e) => (typeof e?.detail === "object" && e.detail?.summary) || (typeof e?.message === "string" && e.message) || "导入失败";

function Unmatched({ rows, types, busy, onFile, onSign, done }) {
  const [sel, setSel] = useState({});
  const [pk, setPk] = useState({});
  const kind = (r) => sel[r.batch] || "material";
  const toMaterial = rows.filter((r) => kind(r) === "material");
  return (
    <section className="mt8" aria-label="未对位">
      <div className="cap">未对位 {rows.length} 份：没有找到本平台的隐藏编号，请选类型</div>
      <div className="tbl-wrap">
      <table className="tbl" aria-label="未对位文件">
        <thead><tr><th align="left">文件</th><th align="left">类型</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.batch}>
              <td className="mono">{r.filename}</td>
              <td>
                <select className="sm" aria-label={`${r.filename} 的类型`} value={kind(r)} onChange={(e) => setSel({ ...sel, [r.batch]: e.target.value })}>
                  {types.map((t) => <option key={t.type} value={t.type}>{t.name}</option>)}
                </select>
                {kind(r) === "signback" && (done[r.batch] ? <span className="sub" role="status"> {done[r.batch].review_note}</span> : (
                  <>
                    {" "}<select className="sm" aria-label={`${r.filename} 的凭证类型`} value={pk[r.batch] || "acceptance"} onChange={(e) => setPk({ ...pk, [r.batch]: e.target.value })}>
                      {PROOF_KINDS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}
                    </select>
                    <SignForm label={`${r.filename} 登记签字凭证`} busy={busy} onSign={(x) => onSign(r, { ...x, kind: pk[r.batch] || "acceptance" })} />
                  </>))}
                {!["material", "signback"].includes(kind(r)) && <span className="sub"> 请到对应页面按该类型登记</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {toMaterial.length > 0 && (
        <button type="button" className="u-btn sm mt6" disabled={busy} onClick={() => onFile(toMaterial)}>归入资料台账（{toMaterial.length} 份）</button>
      )}
    </section>
  );
}

// issue 2008（60-v10 p59-import“应用到中期材料”）：写回按钮写明写到哪；交付件编号显示中文名
const place = (t) => (/^D\d$/.test(t || "") ? delivName(t) : t || "平台");

export default function ImportPanel({ code, onChanged, onIntake, disabled }) {
  const [rows, setRows] = useState([]);       // [{file, res}|{file, err}]
  const [pick, setPick] = useState({});       // {batch: {id: accept|reject}}
  const [done, setDone] = useState({});       // {batch: 写回结果}
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const choose = async (files) => {
    if (!files?.length) return;
    setBusy(true); setErr(""); setPick({}); setDone({});
    const out = [];
    for (const f of Array.from(files)) {
      try { out.push({ file: f, res: await api.importFile(code, f) }); } catch (e) { out.push({ file: f, err: errText(e) }); }
    }
    setRows(out); setBusy(false);
  };
  const apply = async (r) => {
    const p = pick[r.res.batch] || {};
    const ids = (v) => Object.keys(p).filter((k) => p[k] === v);
    setBusy(true); setErr("");
    try {
      const x = await api.importApply(code, r.res.batch, r.file, ids("accept"), ids("reject"));
      setDone({ ...done, [r.res.batch]: x });
      onChanged?.();
    } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };
  const sign = async (res, extra) => {     // #1846 签回件 → 签字凭证登记（文件不保存）
    const r = rows.find((y) => y.res?.batch === res.batch);
    setBusy(true); setErr("");
    try {
      const x = await api.importApply(code, res.batch, r.file, ["proof"], [], extra);
      setDone({ ...done, [res.batch]: x });
      onChanged?.();
    } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };
  const intake = async (list) => {
    setBusy(true); setErr("");
    try {
      const x = await api.materialsIntake(code, list.map((r) => rows.find((y) => y.res?.batch === r.batch).file));
      onIntake?.(x);
      setRows(rows.filter((y) => !list.some((r) => r.batch === y.res?.batch)));
      onChanged?.();
    } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };
  const unmatched = rows.filter((r) => r.res?.status === "unmatched").map((r) => r.res);
  return (
    <div aria-label="导入面板">
      <label className={`drop${busy ? " busy" : ""}`} aria-label="拖入要导入的文件">
        <span>拖入或点击选择文件（可多选）：改好的 Word / PPT、客户回填的 Excel、签回件和资料都从这里进</span>
        <span className="sub">先整份过机密级检测；按隐藏编号自动对位，只收本项目导出的文件</span>
        <input type="file" multiple aria-label="选择要导入的文件" disabled={busy || disabled}
          onChange={(e) => { choose(e.target.files); e.target.value = ""; }} />
      </label>
      {busy && <div className="sub mt6">处理中…</div>}
      {rows.filter((r) => r.err || r.res?.status === "matched").map((r) => {
        const res = r.res;
        if (r.err) {
          return <div key={`e-${r.file.name}`} className="mt8" role="alert"><span className="mono">{r.file.name}</span>{" "}
            <StatusChip tone="danger">未收</StatusChip> <span className="sub">{r.err}</span></div>;
        }
        const ok = done[res.batch];
        const p = pick[res.batch] || {};
        return (
          <section key={res.batch} className="mt8" aria-label={`导入 ${res.filename}`}>
            <div className="row g8 wrap">
              <span className="mono">{res.filename}</span>
              <StatusChip tone="ok">{res.type_name}</StatusChip>
              {res.target && <span className="sub">归属 {res.target}</span>}
            </div>
            {res.type !== "signback" && <Steps label={`${res.filename} 导入流水线`} steps={[["机密级检测", "done", "已通过"], ["编号对位", "done", res.target ? `对上 ${res.target}` : "已对位"],
              ["逐处比对", res.items?.length ? "done" : "wait", `${res.items?.length || 0} 处改动`], ["写回", ok ? "done" : res.items?.length ? "mine" : "wait", ok ? "已写回" : "逐处接受 / 拒绝后应用"]]} />}{/* issue 2008（60-v10 p59-import） */}
            {res.note && <div className="sub">{res.note}</div>}
            {res.type === "signback" && (ok ? <div className="sub mt6" role="status">{ok.review_note}</div>
              : <SignForm label={`${res.filename} 登记签字凭证`} busy={busy} onSign={(x) => sign(res, x)} />)}
            {(["edit", "panorama", "ask"].includes(res.type) || res.session) && (ok ? (
              <div className="sub mt6" role="status">已写回：{res.session ? `${ok.target} 速记 ${ok.notes} 条、标记 ${ok.marks} 处，场次${ok.status_name}`
                : res.type === "ask" ? `书面追问${ok.review_note}`
                : res.type === "panorama" ? `项目全景 ${ok.changed.length} 项${ok.skipped?.length ? `，未写回 ${ok.skipped.length} 项` : ""}`
                : ok.changed.length ? ok.changed.map((c) => `第 ${c.seq} 章 v${c.version}`).join("、") : "正文没有变化"}
                {ok.review_note && `；${ok.review_note}`}</div>
            ) : res.items.length ? (
              <>
                <ImportDiff items={res.items} pick={p} disabled={busy} onPick={(v) => setPick({ ...pick, [res.batch]: v })} />
                <button type="button" className="u-btn pri sm mt6" disabled={busy || !Object.values(p).includes("accept")}
                  onClick={() => apply(r)}>应用到{place(res.target)}（已接受 {Object.values(p).filter((v) => v === "accept").length} 处）</button>
              </>
            ) : <div className="sub">和平台里的一致，没有要写回的改动。</div>)}
          </section>
        );
      })}
      {unmatched.length > 0 && <Unmatched rows={unmatched} types={unmatched[0].types || []} busy={busy} onFile={intake} onSign={sign} done={done} />}
      {err && <div className="err mt6" role="alert">{err}</div>}
    </div>
  );
}

// 页头“导入”：打开同一个导入面板
export function ImportButton({ code, onChanged, disabled }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="u-btn" disabled={disabled} onClick={() => setOpen(true)}>导入</button>
      {open && (
        <Drawer title="导入" onClose={() => setOpen(false)}>
          <ImportPanel code={code} onChanged={onChanged} />
        </Drawer>
      )}
    </>
  );
}
