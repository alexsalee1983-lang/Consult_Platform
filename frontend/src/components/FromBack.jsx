// 六期 A186（issue 1428，54-v4“12 跳转”）：统一来源回跳，合并原 TaskBack（六期 F2）。
// 跨页跳转带 from（地址上的 ?from= 或 RelLink 经路由 state 自动带；任务卡“去处理”记在 sessionStorage），目标页页顶一行“来自：… ｜处理完回到 … ←”；
// issue 1999：从可退回的任务卡进来的，回跳条里带“退回”（交 Agent 重写），退回后回我的任务。
// 办完一律 replace 回来源，后退不回到已办页。从任务卡出来的，待办变化后这张卡不在清单里了就自动回去。
import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { TODOS_EVENT } from "../cockpit/view.js";
import { fromLabel, fromOf } from "../fromBack.js";
import { clearTaskBack, stillOpen, taskBack } from "../tasks/view.js";
import TaskReturn from "./TaskReturn.jsx";

const TASKS = "/my-tasks";
const same = (a, b) => a.split(/[?#]/)[0] === b.split(/[?#]/)[0];

// 页面“办完”时调：回到来源（没有来源回我的任务），replace 掉已办页；state 可带提示（如“已收 1 张”）
export function useDoneBack(fallback = TASKS) {
  const navigate = useNavigate();
  const loc = useLocation();
  const src = fromOf(loc);
  return useCallback((state) => {
    clearTaskBack();
    navigate(src || fallback, state ? { replace: true, state } : { replace: true });
  }, [navigate, src, fallback]);
}

export default function FromBack() {
  const loc = useLocation();
  const { pathname } = loc;
  const navigate = useNavigate();
  const [task, setTask] = useState(() => taskBack());
  useEffect(() => { setTask(taskBack()); }, [pathname]);
  const target = fromOf(loc) || (task ? TASKS : null);
  useEffect(() => {
    if (!task) return undefined;
    const f = () => api.myTasks({ brief: true }).then((d) => {
      if (stillOpen(d.tasks, task)) return;
      clearTaskBack();
      navigate(`${TASKS}?done=1`, { replace: true });
    }).catch(() => {});   // 可忽略：只决定办完后是否自动回我的任务，取不到就留在本页，下次待办变化再判
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, [task, navigate]);
  if (!target || same(target, pathname)) return null;
  const name = fromLabel(target);
  return (
    <div className="row sub from-back" role="navigation" aria-label="来源回跳">
      <span className="u-chip c-c">来自：{name}｜处理完回到
        <Link to={target} replace onClick={clearTaskBack}>{name.split(" › ").pop()} ←</Link></span>
      {task && <span>办完这一项会自动回去</span>}
      {task?.returnable && <TaskReturn kind={task.kind} refId={task.ref_id}
        onDone={() => { clearTaskBack(); navigate(TASKS, { replace: true, state: { notice: "已退回，交 Agent 重写" } }); }} />}
    </div>
  );
}
