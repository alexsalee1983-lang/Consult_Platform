// 驾驶舱共用数据（五期 A75）：左栏、全景、输入 / 需求 / 分析 / 输出四页都从这里取待办，保证计数同源。
// 只读已有接口（项目、全景、任务箱、定制项、分析判断台、A73 变更单与修订指令）；办完待办（notifyTodos）或换页时重新取数。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { cockpitTodos, gates, TODOS_EVENT } from "./view.js";

// own：页面已取到的数据（如分析页的判断台），传进来就不重复取
export function useCockpit(code, dep, own = {}) {
  const [d, setD] = useState({});
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, []);
  useEffect(() => {
    let live = true;
    const put = (k) => (v) => live && setD((o) => ({ ...o, [k]: v }));
    api.project(code).then(put("p")).catch(() => {});
    api.panorama(code).then(put("pano")).catch(() => {});
    api.customizations(code).then((r) => { put("cust")(r.items); put("needs")(r.needs_update || {}); }).catch(() => {});   // 六期 A99：needs_update 标节点“需更新”
    api.myTasks().then((r) => put("tasks")(r.tasks)).catch(() => {});   // 六期 A75：任务箱按项目筛选
    if (!own.desk) api.analysisDesk(code).then(put("desk")).catch(() => {});
    // A73（#668）变更单与修订指令；接口未上线时取不到就不算
    if (!own.orders) api.changeOrders(code).then((r) => put("orders")(r.items)).catch(() => {});
    if (!own.revs) api.revisionInstructions(code).then(put("revs")).catch(() => {});
    return () => { live = false; };
  }, [code, dep, tick, !own.desk, !own.orders, !own.revs]);   // eslint-disable-line react-hooks/exhaustive-deps
  const base = `/project/${encodeURIComponent(code)}`;
  const items = cockpitTodos({ ...d, ...own, code, base });
  const gate = gates(d.pano).find((g) => g.state === "cur") || null;
  return { ...d, ...own, items, gate };
}
