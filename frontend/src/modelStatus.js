// 六期 issue 1764（总成 v3.5 附录 F.3 第 4 条）：模型 / 网关不可用时的前端降级。
// 数据只取 GET /api/model-status（issue 1763）：unavailable 是否判“模型不可用”，queued 本人已排队等恢复的任务数。
// 全页共用一份状态：有组件在用时每分钟取一次，取不到按“可用”处理（只是提示，不挡程序功能，也不显示错误细节）。
import { useEffect, useState } from "react";
import { api } from "./api.js";
import { WAIT_NAME } from "./cockpit/nodeState.js";

export const POLL_MS = 60000;
export const DOWN_TIP = "Agent 暂不可用：模型恢复后再让 Agent 起草；已排队的会自动继续";
export const WAIT_TEXT = WAIT_NAME;
export const downText = (n) => `Agent 暂不可用 · 已排队 ${Number(n) || 0} 项 · 恢复后自动继续`;

const UP = { unavailable: false, queued: 0 };
let cur = UP;
const subs = new Set();
let timer = null;

function set(next) {
  cur = next;
  subs.forEach((f) => f(cur));
}

export function refreshModelStatus() {
  const p = api.modelStatus ? api.modelStatus() : null;
  return Promise.resolve(p)
    .then((d) => set(d && typeof d === "object" ? { unavailable: !!d.unavailable, queued: Number(d.queued) || 0 } : UP))
    .catch(() => set(UP));   // 可忽略：只是降级提示，取不到按可用显示，后端照常排队
}

export function useModelStatus() {
  const [s, setS] = useState(cur);
  useEffect(() => {
    subs.add(setS);
    if (subs.size === 1) {
      refreshModelStatus();
      timer = setInterval(refreshModelStatus, POLL_MS);
    } else setS(cur);
    return () => {
      subs.delete(setS);
      if (subs.size === 0) { clearInterval(timer); timer = null; cur = UP; }   // 没人用就停，下次进页重取
    };
  }, []);
  return s;
}

export const useModelDown = () => useModelStatus().unavailable;
