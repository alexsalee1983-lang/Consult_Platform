// 走查 C5（总成 v3.5 第四节“完成”行）：知识卡乐观更新。
// 点“认可 / 通过”后卡立即移到“已处理 · 等重算”（本地 pend），接口失败退回原处并提示；
// 后端按单格增量重算（只算受影响检查点），排队 / 重算中的由 myTasks.rechecking 给出；重算完关卡并提示，
// 格子没变好的由后端以 kb_recheck 卡退回待处理（写明原因）。

import { taskKey } from "./view.js";

// pend 项：{ key, title, ok }；ok = 接口已成功，只等服务端清单不再含这张卡
export const pendKeys = (pend) => new Set(pend.map((p) => p.key));

export const hidePending = (tasks, pend) => {
  const k = pendKeys(pend);
  return k.size ? tasks.filter((t) => !k.has(taskKey(t))) : tasks;
};

// 服务端清单刷新后：接口已成功且清单里已没有这张卡的本地项收掉（之后由 rechecking 或关卡提示接手）
export const settle = (pend, tasks) => {
  const live = new Set(tasks.map(taskKey));
  return pend.filter((p) => !p.ok || live.has(p.key));
};

// “已处理 · 等重算”分组：本地乐观项 + 服务端排队中的单格重算（按任务编号去重）
export const recheckRows = (pend, rechecking = []) => [
  ...pend.map((p) => ({ key: p.key, title: p.title })),
  ...rechecking.map((r) => ({ key: `job:${r.job}`, title: `${r.doc_id || "条目"} 已认可` })),
];

// 两次刷新之间离开排队的重算：退回的（kb_recheck 卡 ref_id 即任务编号）与关卡的分开数
export function finished(prev = [], next = [], tasks = []) {
  const now = new Set(next.map((r) => r.job));
  const back = new Set(tasks.filter((t) => t.kind === "kb_recheck").map((t) => t.ref_id));
  const gone = prev.filter((r) => !now.has(r.job));
  const returned = gone.filter((r) => back.has(r.job)).length;
  return { closed: gone.length - returned, returned };
}

export const finishedText = ({ closed, returned }) => (closed || returned
  ? `格子重算完成：${closed ? `${closed} 张变好已关卡` : ""}${closed && returned ? "，" : ""}${returned ? `${returned} 张没变好已退回待处理` : ""}`
  : "");

// 乐观执行：先移走，再调接口；失败退回并把原因交给 onFail
export async function optimistic(t, run, setPend, onFail) {
  const key = taskKey(t);
  setPend((p) => [...p.filter((x) => x.key !== key), { key, title: t.title, ok: false }]);
  try {
    await run();
  } catch (e) {
    setPend((p) => p.filter((x) => x.key !== key));
    onFail(`${t.title}：提交失败，已退回待处理（${e.message || "请稍后重试"}）`);
    return false;
  }
  setPend((p) => p.map((x) => (x.key === key ? { ...x, ok: true } : x)));
  return true;
}
