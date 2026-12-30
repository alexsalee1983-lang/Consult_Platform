// 六期 issue 2499（决策记录 2026-12-30 两步法）：回答引用分两类显示。
// “知识库依据”：库内条目，带条目编号、版本、条款号，可直接引用；“网络参考”：联网搜索结果，未入库、不可作依据，
// 可一键提交入库候选（走投料箱，经知识审核入库后才能作依据）。带网址、没有条目编号或标了 kind=web 的一律算网络参考。
import { useState } from "react";
import { api } from "../api.js";
import { FeedbackKeys, useKbFeedback } from "./KbFeedback.jsx";

const isWeb = (r) => r && (r.kind === "web" || (!r.doc_id && r.url));

export function splitRefs(refs = [], webRefs = []) {
  const basis = (refs || []).filter((r) => r && !isWeb(r));
  const seen = new Set();
  const web = [...(refs || []).filter(isWeb), ...(webRefs || [])].filter((r) => {
    if (!r?.url || seen.has(r.url)) return false;
    seen.add(r.url);
    return true;
  });
  return { basis, web };
}

const hostOf = (url) => { try { return new URL(url).host; } catch { return ""; } };

// 依据原文卡：条目编号、版本、出处；项目对话里可标“有用 / 过时 / 不对”（三期 B29）
export function SourceCards({ refs, code, messageId, label = "依据" }) {
  const fb = useKbFeedback(code, code && messageId && refs?.length ? { message_id: messageId } : null);
  if (!refs || refs.length === 0) return null;
  return (
    <details className="refs refs-c" aria-label="依据原文卡">
      <summary className="sub">{label} {refs.length} 条（可直接引用，点开看条款号、版本与出处）</summary>
      {refs.map((r) => (
        <div key={r.doc_id} className="row g6 wrap mt4">
          <span className="ref" title={r.heading || r.title}>
            <span className="mono">{r.doc_id}</span>{r.version ? ` v${r.version}` : ""} {r.title}{r.heading ? ` · ${r.heading}` : ""}
          </span>
          {r.citation && <span className="sub">出处：{r.citation}</span>}
          {code && messageId && <FeedbackKeys docId={r.doc_id} fb={fb} />}
        </div>
      ))}
    </details>
  );
}

function candidateMd(r) {
  return [`# 网络参考：${r.title || hostOf(r.url)}`, "", `- 网址：${r.url}`, "- 来源：联网搜索（未入库，不可作依据），顾问提交入库候选",
    "", r.summary || ""].join("\n");
}

// 网络参考：只显示网址文字（平台不联网，不做外链跳转）；提交入库候选 = 投一份 md 进投料箱，不带项目
export function WebRefs({ refs }) {
  const [state, setState] = useState({});
  if (!refs || refs.length === 0) return null;
  async function submit(r) {
    setState((s) => ({ ...s, [r.url]: "busy" }));
    try {
      const name = `网络参考-${hostOf(r.url) || "web"}.md`;
      await api.kbUpload(new File([candidateMd(r)], name, { type: "text/markdown" }), {});
      setState((s) => ({ ...s, [r.url]: "done" }));
    } catch (e) {
      setState((s) => ({ ...s, [r.url]: `没提交上：${e.detail?.summary || e.message}` }));
    }
  }
  return (
    <section className="refs refs-c refs-web" aria-label="网络参考">
      <div className="sub">网络参考 {refs.length} 条（联网搜索结果，未入库，不可作依据；要引用先提交入库候选，经知识审核入库后才算依据）</div>
      {refs.map((r) => {
        const st = state[r.url];
        return (
          <div key={r.url} className="row g6 wrap mt4">
            <span className="ref web" title={r.url}>{r.title || hostOf(r.url)} · <span className="mono">{hostOf(r.url)}</span></span>
            <span className="sub mono">{r.url}</span>
            {st === "done" ? <span className="sub">已提交入库候选</span>
              : <button type="button" className="u-btn sm" disabled={st === "busy"} onClick={() => submit(r)}>提交入库候选</button>}
            {st && st !== "done" && st !== "busy" && <span className="err">{st}</span>}
          </div>
        );
      })}
    </section>
  );
}

export function RefGroups({ refs, webRefs, code, messageId }) {
  const { basis, web } = splitRefs(refs, webRefs);
  if (!basis.length && !web.length) return null;
  return (
    <>
      {basis.length > 0 && (
        <section aria-label="知识库依据">
          <SourceCards refs={basis} code={code} messageId={messageId} label="知识库依据" />
        </section>
      )}
      <WebRefs refs={web} />
    </>
  );
}
