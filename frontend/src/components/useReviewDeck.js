// 六期 A246（issue 1603）：评审 PPT 工作台的数据钩子。与组件 ReviewDeck.jsx 分开，组件按需加载（主包 G12 预算）。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";

const tabTo = (code, tab) => `/project/${encodeURIComponent(code)}/n4-plan?part=slides&tab=${tab}`;

// 数据与当前页：SlidesPage 调用，把目录、批注、来源交给外壳，把本体交给中间栏
export function useReviewDeck(code, on = true) {
  const [v, setV] = useState(null);
  const [error, setError] = useState("");
  const [cur, setCur] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => {
    setError("");
    Promise.resolve().then(() => api.reviewDeck(code)).then(setV).catch((e) => setError(e.message || "加载失败"));
  }, [code]);
  useEffect(() => { if (on) load(); }, [on, load]);
  const run = useCallback(async (fn, ok = "") => {
    setMsg("");
    try { setV(await fn()); if (ok) setMsg(ok); return true; } catch (e) { setMsg(e.message || "操作失败"); return false; }
  }, []);
  const slides = v?.slides || [];
  const sel = slides.find((s) => s.key === cur) || slides[0] || null;
  const extra = !v ? {} : {
    toc: v.status === "wait" ? [{ id: "wait", text: "等前置" }] : slides.map((s) => ({ id: s.key, text: `${s.no} ${s.title}`, stale: s.stale })),
    items: slides.map((s) => ({ id: s.key, stale: s.stale })),
    pend: v.stale || 0,
    review: sel ? {
      comments: sel.comments.map((c) => ({ who: c.who, text: c.text })),
      basis: sel.src.length ? sel.src.map((s) => ({ label: s.label, to: tabTo(code, s.tab) })) : [{ label: "固定文本（平台）" }],
      versions: [{ v: sel.version ? `v${sel.version}` : "v0", note: sel.edited ? "人工改过" : "程序汇总" }],
    } : {},
  };
  return { v, error, load, sel, setCur, msg, run, extra };
}
