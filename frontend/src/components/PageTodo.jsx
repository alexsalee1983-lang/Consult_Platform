// 六期 A247（总成 2.10 每页四层的第二层；演示 v10 renderNH 的 p9-todo）：“待你处理（N）”公共组件，各页只传过滤条件。
// 数据只取我的任务（/api/my-tasks，与左栏角标、驾驶舱“本项目待办”同一张任务表）：按 项目 + 页面 过滤，
// 计数口径与左栏 mineBySeg 完全一致（角标 = 本页待你处理数）；卡片“消失”由任务办完后重新取数驱动，不靠前端隐藏。
// 每张卡：级别（签 / 审 …）、做什么、截止日（逾期红字）、一个主按钮；没有待办时一行“无事可做 · 下一步：MM-DD 事项”，
// 下一步取项目计划里最近一件未完成的里程碑（读计划，不手写）。
import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { dueInfo, mmdd } from "../fmt.js";
import { segOfLink } from "../cockpit/nodeState.js";
import { TODOS_EVENT } from "../cockpit/view.js";
import { fromState } from "../fromBack.js";
import { byProject } from "../tasks/view.js";
import { LoadFail, useFails } from "./common.jsx";

const LV = { sign: "签", approve: "审", exception: "例外", material: "补资料" };
const ORDER = { sign: 0, approve: 1 };

// 本页待你处理：seg 为空 = 整个项目（驾驶舱，同 projectTally）；否则与左栏 mineBySeg 同一过滤
export function pageTodos(tasks, code, seg = "") {
  const xs = byProject(tasks, code).filter((t) => t.project_code === code && (!seg || segOfLink(t.link, code) === seg));
  return xs.map((t, i) => [t, i]).sort((a, b) => (ORDER[a[0].group] ?? 2) - (ORDER[b[0].group] ?? 2) || a[1] - b[1]).map(([t]) => t);
}

// 下一步：计划里最近一件未完成、日期不早于今天的里程碑
export function nextStep(plan) {
  if (!plan) return "";
  const today = plan.today || "";
  const xs = (plan.milestones || []).filter((m) => m.status !== "done")
    .map((m) => ({ d: m.predicted || m.planned, what: m.what || m.stage || "" }))
    .filter((m) => m.d && m.d >= today).sort((a, b) => (a.d < b.d ? -1 : a.d > b.d ? 1 : 0));
  return xs.length ? `${mmdd(xs[0].d)} ${xs[0].what}` : "";
}

export default function PageTodo({ code, seg = "" }) {
  const { pathname, search } = useLocation();
  const [tasks, setTasks] = useState(null);
  const [plan, setPlan] = useState(null);
  const [tick, setTick] = useState(0);
  const { bad, load } = useFails();
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, []);
  useEffect(() => {
    load("t", () => api.myTasks({ brief: true }), (r) => setTasks(r.tasks || []));
  }, [tick, load]);
  const L = tasks ? pageTodos(tasks, code, seg) : null;
  const empty = L && L.length === 0;
  useEffect(() => {
    if (!empty) return;
    load("p", () => api.pm(code), (d) => setPlan(d.plan || null));   // 可忽略：取不到计划时“下一步”写“看驾驶舱”
  }, [empty, code, load]);
  const retry = useCallback(() => setTick((t) => t + 1), []);
  if (bad.t) return <LoadFail what="待你处理" onRetry={retry} />;
  if (!L) return null;
  if (empty) {
    return (
      <div className="ptodo empty" aria-label="待你处理（0）">
        无事可做 · 下一步：<b>{nextStep(plan) || "看驾驶舱"}</b>
      </div>
    );
  }
  return (
    <section className="ptodo" aria-label={`待你处理（${L.length}）`}>
      <div className="pth">待你处理（{L.length}）</div>
      {L.map((t) => (
        <div key={`${t.kind}:${t.ref_id}:${t.part || 0}`} className="ptc" data-kind={t.kind}>
          <span className={`u-chip ${t.group === "sign" ? "v" : "a"}`}>{LV[t.group] || "待办"}</span>
          <span className="ptt">{t.title}</span>
          {t.due && <span className={`pdue${t.overdue || dueInfo(t.due).late ? " late" : ""}`}>截止 <b>{dueInfo(t.due).text}</b></span>}
          {!t.due && t.overdue && <span className="pdue late">已逾期</span>}
          {t.link && <Link className="u-btn sm pri" to={t.link} state={fromState(t.link, pathname + search)}>{t.action || "去处理"}</Link>}
        </div>
      ))}
    </section>
  );
}
