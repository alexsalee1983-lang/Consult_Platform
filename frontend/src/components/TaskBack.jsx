import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { TODOS_EVENT } from "../cockpit/view.js";
import { clearTaskBack, stillOpen, taskBack } from "../tasks/view.js";

// 六期 F2（走查 14 条）：从“我的任务”点“去处理”出来，页顶一行“← 回到我的任务”；
// 办完（页面发出待办变化、这张卡已不在清单里）自动回我的任务。离开任务流（走到别处再回）由“我的任务”页清掉。
export default function TaskBack() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const [back, setBack] = useState(() => taskBack());
  useEffect(() => { setBack(taskBack()); }, [pathname]);
  useEffect(() => {
    if (!back) return undefined;
    const f = () => api.myTasks().then((d) => {
      if (stillOpen(d.tasks, back)) return;
      clearTaskBack();
      navigate("/my-tasks?done=1");
    }).catch(() => {});   // 可忽略：只决定办完后是否自动回我的任务，取不到就留在本页，下次待办变化再判
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, [back, navigate]);
  if (!back || pathname === "/my-tasks") return null;
  return (
    <div className="row sub" role="navigation" aria-label="回到我的任务" style={{ gap: 8, marginBottom: 8 }}>
      <Link to="/my-tasks" onClick={clearTaskBack}>← 回到我的任务</Link>
      <span>办完这一项会自动回去</span>
    </div>
  );
}
