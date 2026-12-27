// 六期 A218（#1511）：产品模板包（60-v7 公司模板页“产品模板包”、版本与审批页“产品模板包 · 版本记录”、
// 交付件页“模板与样例”）。SOC、IRE 于 12-15 作为 v1 生效、待专家复核；只读预览报告框架、问卷、访谈提纲，
// 改动走 公司模板 › 版本与审批 的新版候选。新立项按产品默认套当前生效版，项目只记版本号。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading, LoadFail } from "./common.jsx";
import { EmptyState, StatusChip } from "./kit.jsx";
import RelLink from "./RelLink.jsx";

const LEVEL_TONE = { 签: "danger", 审: "warn", 看: "info" };

function VersionChips({ v }) {
  if (!v) return <StatusChip>未生效</StatusChip>;
  return (
    <>
      <StatusChip tone="ok">{v.status_name} {v.version}</StatusChip>
      {v.expert_pending && <> <StatusChip tone="warn">待专家复核</StatusChip></>}
    </>
  );
}

// 一个模板包：文件清单 + 点开预览 md 原文
export function PackPreview({ product, onClose }) {
  const [pack, setPack] = useState(null);
  const [failed, setFailed] = useState(false);
  const [doc, setDoc] = useState(null);
  const [msg, setMsg] = useState("");
  useEffect(() => {
    let live = true;
    setPack(null); setDoc(null); setFailed(false);
    api.templatePack(product).then((r) => live && setPack(r), () => live && setFailed(true));
    return () => { live = false; };
  }, [product]);
  if (failed) return <LoadFail what="模板包" onRetry={() => { setFailed(false); api.templatePack(product).then(setPack, () => setFailed(true)); }} />;
  if (!pack) return <Loading />;
  const open = (f) => api.templatePackFile(product, f.key).then((r) => { setDoc(r); setMsg(""); }, (e) => setMsg(e?.message || "没有打开"));
  return (
    <section className="pnl pad" aria-label={`${pack.name}预览`}>
      <div className="sb">
        <span className="row g6"><b>{pack.name} {pack.current?.version}</b><VersionChips v={pack.current} /></span>
        {onClose && <button type="button" className="u-btn sm" onClick={onClose}>收起</button>}
      </div>
      <div className="sub">只读预览；改动走 公司模板 › 版本与审批 的新版候选。</div>
      <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>文件</th><th>类别</th><th>审阅级</th><th></th></tr></thead>
          <tbody>{pack.files.map((f) => (
            <tr key={f.key}>
              <td>{f.title}</td>
              <td className="sub">{f.kind_name || "—"}</td>
              <td><StatusChip tone={LEVEL_TONE[f.level]}>{f.level}</StatusChip></td>
              <td><button type="button" className="u-btn sm" onClick={() => open(f)}>预览{f.kind_name ? f.kind_name : ""}</button></td>
            </tr>))}
          </tbody>
        </table>
      </div>
      {msg && <div className="sub" role="status">{msg}</div>}
      {doc && (
        <div aria-label={`预览 · ${doc.title}`}>
          <div className="sb"><b className="sm">{doc.title} · {doc.version}</b><button type="button" className="u-btn sm" onClick={() => setDoc(null)}>关闭预览</button></div>
          <div className="assist-text">{doc.text}</div>
          <div className="sub">虚拟样例；内容为差距分析、符合性初判与整改建议，不构成测评或认证结论。</div>
        </div>
      )}
    </section>
  );
}

// 规则与阈值 › 公司模板 › 产品模板包：列表 + 版本记录
// part："list" 只出模板包列表（公司模板页签），"versions" 只出版本记录（版本与审批页签），不传两块都出
export default function TemplatePacks({ part }) {
  const [packs, setPacks] = useState(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState("");
  const load = () => { setFailed(false); api.templatePacks().then((r) => setPacks(r.packs || []), () => setFailed(true)); };
  useEffect(load, []);
  if (failed) return <LoadFail what="产品模板包" onRetry={load} />;
  if (!packs) return <Loading />;
  if (!packs.length) return <EmptyState title="还没有产品模板包">由知识管理员在 公司模板 › 版本与审批 登记新版候选。</EmptyState>;
  const lv = (p, l) => p.files.filter((f) => f.level === l).length;
  return (
    <>
      {part !== "versions" && <section className="pnl pad" aria-label="产品模板包">
        <div className="sb"><h3 className="h2">产品模板包</h3>
          <span className="sub">SOC、IRE 于 12-15 作为 v1 生效（统筹首稿，待专家复核）；新立项默认套当前生效版</span></div>
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>产品</th><th>文件</th><th>签 · 审 · 看</th><th>示例项目</th><th>版本</th><th></th></tr></thead>
            <tbody>{packs.map((p) => (
              <tr key={p.product}>
                <td>{p.name}</td>
                <td className="sub">{p.files.length} 个</td>
                <td className="mono">{lv(p, "签")} · {lv(p, "审")} · {lv(p, "看")}</td>
                <td className="mono">{p.example_project || "—"}</td>
                <td><VersionChips v={p.current} /></td>
                <td><button type="button" className="u-btn sm" onClick={() => setOpen(open === p.product ? "" : p.product)}>预览</button></td>
              </tr>))}
            </tbody>
          </table>
        </div>
      </section>}
      {open && <PackPreview product={open} onClose={() => setOpen("")} />}
      {part !== "list" && <section className="pnl pad" aria-label="产品模板包版本记录">
        <h3 className="h2">产品模板包 · 版本记录</h3>
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>模板包</th><th>版本</th><th>日期</th><th>来源</th><th>状态</th><th></th></tr></thead>
            <tbody>{packs.flatMap((p) => p.versions.map((v) => (
              <tr key={`${p.product}-${v.version}`}>
                <td>{p.name}</td><td>{v.label}</td><td>{v.date}</td><td>{v.source}</td><td><VersionChips v={v} /></td>
                <td><button type="button" className="u-btn sm" onClick={() => setOpen(open === p.product ? "" : p.product)}>预览</button></td>
              </tr>)))}
            </tbody>
          </table>
        </div>
        <div className="sub">“待专家复核”不挡使用；复核意见走新版候选，生效为 v1.1。</div>
      </section>}
    </>
  );
}

// 交付管理 › 交付件：模板与样例（本项目所用模板包 + 其他产品包可预览）
export function PackSamples({ p }) {
  const [packs, setPacks] = useState(null);
  const [open, setOpen] = useState("");
  useEffect(() => { api.templatePacks().then((r) => setPacks(r.packs || []), () => setPacks([])); }, []);
  if (!packs) return null;
  const used = p.template_pack;
  return (
    <section className="pnl pad" aria-label="模板与样例">
      <div className="sb"><h3 className="h2">模板与样例</h3><RelLink to="/settings/rules?tab=tpl">公司模板</RelLink></div>
      <div className="sub">
        {used ? <>本项目套用 <b>{used.product} 模板包 {used.version}</b>（立项时的生效版）</> : "本项目立项时没有套用产品模板包"}
      </div>
      <div className="row g6 mt6">
        {used && <button type="button" className="u-btn sm pri" onClick={() => setOpen(open === used.product ? "" : used.product)}>预览模板包</button>}
        {packs.filter((x) => x.product !== used?.product).map((x) => (
          <button key={x.product} type="button" className="u-btn sm ghost"
            onClick={() => setOpen(open === x.product ? "" : x.product)}>{x.product} 包 {x.current?.version || ""}</button>
        ))}
      </div>
      {open && <PackPreview product={open} onClose={() => setOpen("")} />}
    </section>
  );
}
