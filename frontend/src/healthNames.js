// 六期 v10.2（总成 2.13 第 3 条、附录 H.1，issue 2563）：组件名表与状态文案，左栏系统状态与平台管理“组件状况”共用这一份。
// 原因类别只映射名称，不显示密钥、地址和报错原文；后端 /api/health 给 reasons（组件 → 类别）与 last_failed（组件 → 时间）时优先用，
// 没给时（线 1 H.2 未合入前）从 “down: …” 文本推断类别。
import { fmtTime } from "./localDate.js";

export const CHECKS = {
  database: "数据库", kb_database: "知识区数据库", redis: "缓存", object_storage: "对象存储", worker: "后台任务",
  llm: "大模型", embedding: "向量服务", rerank: "重排服务", review_family: "审核模型家族",
};

// 后端原因码 → 中文类别（H.2：密钥被拒、欠费、超时、连不上、未启用）；已是中文的原样用
// issue 2621：补后端 api/health.py 实际下发的 auth_rejected、not_enabled、other
const REASON_CODES = { auth: "密钥被拒", key_rejected: "密钥被拒", auth_rejected: "密钥被拒", not_enabled: "未启用", other: "其他", billing: "欠费", quota: "欠费", timeout: "超时", connect: "连不上", unreachable: "连不上", disabled: "未启用", config: "配置不符", http: "服务返回错误" };

const DOWN_KINDS = [
  [/\b40[13]\b/, "密钥被拒"], [/\b402\b/, "欠费"], [/timeout|超时/i, "超时"], [/connect|refused|连不上|连接/i, "连不上"],
  [/没有|写错|配置有误|不存在/, "配置不符"], [/被拒绝/, "请求被拒绝"], [/\bHTTP \d+/, "服务返回错误"],
];

export function downReason(v) {
  const s = String(v).replace(/^down:\s*/, "");
  return (DOWN_KINDS.find(([re]) => re.test(s)) || [null, "其他"])[1];
}

// 某组件的原因类别：后端给的优先，否则推断；正常 / 未启用的组件返回空串
export function reasonOf(health, k) {
  const given = health?.reasons?.[k];
  if (given) return health?.reason_labels?.[given] || REASON_CODES[given] || String(given);   // 后端下发的中文名优先
  const v = String(health?.checks?.[k] ?? "");
  return v.startsWith("down") ? downReason(v) : "";
}

export function statusText(v, reason = "") {
  const s = String(v);
  if (s === "ok") return "正常";
  if (s === "configured") return "已接入";
  if (s.startsWith("demo")) return "演示模式";
  if (s.startsWith("not enabled")) return "未启用";
  if (s.startsWith("warn")) return "告警";
  if (s.startsWith("down")) return `异常·${reason || downReason(s)}`;
  return "异常";
}

export function statusCls(v) {
  const s = String(v);
  if (s === "ok" || s === "configured") return "tx-ok";
  if (s.startsWith("down")) return "tx-r";
  if (s.startsWith("warn")) return "tx-a";
  return "tx-3";
}

const bad = (v) => /^(down|warn)/.test(String(v));
const nameOf = (k) => CHECKS[k] || k;

// 左栏一行：全部正常 → 系统正常；否则写第一个异常组件“组件名异常·原因类别”（review_family 只告警，不影响总状态）
export function healthLine(health) {
  if (!health) return "检查中";
  const checks = health.checks || {};
  const down = Object.keys(checks).find((k) => k !== "review_family" && String(checks[k]).startsWith("down"));
  if (down) return `${nameOf(down)}异常·${reasonOf(health, down)}`;
  if (health.status !== "ok") return "系统异常";
  return bad(checks.review_family) ? "系统正常·审核模型家族告警" : "系统正常";
}

// 悬停：列出各组件状态与最近失败时间，不含原文
export function healthTip(health) {
  const checks = health?.checks || {};
  const rows = Object.entries(checks).map(([k, v]) => {
    const t = health?.last_failed?.[k];
    return `${nameOf(k)} ${statusText(v, reasonOf(health, k))}${bad(v) && t ? `（最近失败 ${fmtTime(t, { short: true })}；下次定时检查通过即恢复）` : ""}`;
  });
  return rows.length ? `组件状况：${rows.join(" · ")}` : undefined;
}
