// 驾驶舱共用数据（五期 A75）：左栏、全景、输入 / 需求 / 分析 / 输出四页都从这里取待办，保证计数同源。
// 只读已有接口（项目、全景、任务箱、定制项、分析判断台、A73 变更单与修订指令）；办完待办（notifyTodos）或换页时重新取数。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useFails } from "../components/common.jsx";
import { cockpitTodos, gates, TODOS_EVENT } from "./view.js";

// own：页面已取到的数据（如分析页的判断台），传进来就不重复取
export function useCockpit(code, dep, own = {}) {
  const [d, setD] = useState({});
  const [tick, setTick] = useState(0);
  const { bad, load: track } = useFails();
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, []);
  useEffect(() => {
    let live = true;
    // 六期 A157（CX28）：失败只记在 bad 里，由卡片显示“这部分没取到，重试”；数据保持“未取到”，不再冒充为空
    const put = (k) => (v) => live && setD((o) => ({ ...o, [k]: v }));
    track("p", () => api.project(code), put("p"));
    track("pano", () => api.panorama(code), put("pano"));
    track("cust", () => api.customizations(code), (r) => put("cust")(r.items));
    track("tasks", () => api.myTasks({ brief: true }), (r) => put("tasks")(r.tasks));   // 六期 A75：任务箱按项目筛选
    if (!own.desk) track("desk", () => api.analysisDesk(code), put("desk"));
    // A73（#668）变更单与修订指令
    if (!own.orders) track("orders", () => api.changeOrders(code), (r) => put("orders")(r.items));
    if (!own.revs) track("revs", () => api.revisionInstructions(code), put("revs"));
    return () => { live = false; };
  }, [code, dep, tick, track, !own.desk, !own.orders, !own.revs]);   // eslint-disable-line react-hooks/exhaustive-deps
  const base = `/project/${encodeURIComponent(code)}`;
  const items = cockpitTodos({ ...d, ...own, code, base });
  const gate = gates(d.pano).find((g) => g.state === "cur") || null;
  const failed = Object.keys(bad).filter((k) => bad[k]);
  return { ...d, ...own, items, gate, failed, retry: () => setTick((t) => t + 1) };
}
