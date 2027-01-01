// issue 1606（A249；总成 v3.5 2.10、2.11 第 7 条）：工作台“定稿”取审阅级并调后端定稿入口（按级分流）。
// 取级失败按签级（宁严勿宽）；定稿不做乐观更新，等服务端确认（总成 2.9 第 2 条）。
import { useEffect, useState } from "react";
import { api } from "../api.js";

export function useFinal(code, dcode) {
  const [tier, setTier] = useState(null);
  useEffect(() => {
    let on = true;
    if (!code || !dcode) return undefined;
    Promise.resolve().then(() => api.reviewTier?.(code, dcode)).then((t) => { if (on && t) setTier(t); }).catch(() => {});   // 可忽略：取不到审阅级按签级（宁严勿宽）
    return () => { on = false; };
  }, [code, dcode]);
  const level = tier?.level || "sign";
  const sections = level === "review" ? (tier.sections || []).filter((s) => s.version) : [];
  const pending = sections.filter((s) => !s.passed).length;
  // #1724：审级的“通过”入口；后端返回新的审阅级视图，直接替换（不做乐观更新）
  const keep = (t) => { if (t) setTier(t); return t; };
  return {
    level, pending, sections, bulkPassable: level === "review" ? tier.bulk_passable || 0 : 0,
    selfCheck: tier?.self_check || null,   // issue 2477：定稿前置“草稿通过自检”
    onPass: (seq) => api.reviewPass(code, dcode, seq).then(keep),
    onBatchPass: () => api.reviewBulkPass(code, dcode).then(keep),
    finalize: () => api.finalize(code, dcode),
  };
}
