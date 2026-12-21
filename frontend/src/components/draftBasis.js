// issue 1898：起草依据齐前置的判断与取数，单独成块，只随用到它的工序页分块加载（不进主包，G12 体积预算）。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { fillLink, handCards } from "../gate0.js";
import { chapterName } from "../kbWritable.js";

// issue 1898（总成附录 C“各工序页 · 让 Agent 起草”前置 = 依据齐）：取后端 kb-precheck，只按交付件筛章节、不另算。
// 本交付件有“无知识”章节即依据不齐（短板能写、要核对，不拦）；业务负责人在取舍卡选了“不等，按勉强写”即放行；需求未定义或取不到不拦。
export function draftBasis(pre, dcode) {
  if (!pre?.defined || !dcode) return { ok: true, missing: [], card: null };
  if (pre.decision?.state === "decided" && pre.decision.choice === "go") return { ok: true, missing: [], card: null };
  const mine = (pre.chapters || []).filter((c) => c.status === "blocked" && (c.chapter || "").split(".")[1] === dcode);
  if (!mine.length) return { ok: true, missing: [], card: null };
  const keys = new Set(mine.map((c) => c.chapter));
  const card = handCards(pre).find((x) => keys.has(x.key)) || { key: mine[0].chapter, name: chapterName(mine[0].chapter, pre.product), gapId: null };
  return { ok: false, missing: mine.map((c) => chapterName(c.chapter, pre.product)), card };
}

export const basisTip = (b) => `依据不齐：缺 ${b.missing.slice(0, 3).join("、")}${b.missing.length > 3 ? ` 等 ${b.missing.length} 章` : ""} 的知识，补齐后再起草`;

// 依据取后端知识预检（GET 共用缓存）；取不到按依据齐处理，不因预检失败拦起草。返回值直接交给 AgentButton 的 basis
export function useDraftBasis(code, dcode) {
  const [pre, setPre] = useState(null);
  const auth = useAuth();
  useEffect(() => {
    let live = true;
    setPre(null);
    if (code && dcode) Promise.resolve().then(() => api.kbPrecheck(code)).then((r) => { if (live) setPre(r); }).catch(() => {});   // 可忽略：预检取不到按依据齐处理，不拦起草
    return () => { live = false; };
  }, [code, dcode]);
  const b = draftBasis(pre, dcode);
  return b.ok ? b : { ...b, tip: basisTip(b), to: fillLink(b.card, auth?.user) };
}
