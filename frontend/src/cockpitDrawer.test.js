// 四期 A41：驾驶舱抽屉的当前页上下文与本项目“待我处理”
import { test } from "node:test";
import assert from "node:assert/strict";
import { advisorFullPath, pageContext, pickConversation, projectTodos } from "./cockpitDrawer.js";

test("当前页：工序树各页、项目管理页、旧路由与交付件页（六期 A127）", () => {
  assert.equal(pageContext("/project/BANK-A"), "驾驶舱");
  assert.equal(pageContext("/project/BANK-A/"), "驾驶舱");
  assert.equal(pageContext("/project/BANK-A/n2-run"), "现场访谈 · 现场");
  assert.equal(pageContext("/project/BANK-A/input"), "现场访谈 · 准备");
  assert.equal(pageContext("/project/BANK-A/requirements"), "交付管理 · 变更");   // 需求页已删（issue 924），旧链接落到变更
  assert.equal(pageContext("/project/BANK-A/analysis"), "中期汇报 · 事实");
  assert.equal(pageContext("/project/BANK-A/output"), "交付管理 · 交付件");
  assert.equal(pageContext("/project/BANK-A/settings"), "交付设置");
  assert.equal(pageContext("/project/BANK-A/deliverables"), "交付管理 · 交付件");
  assert.equal(pageContext("/project/BANK-A/deliverables/D4"), "交付管理 · 交付件");
  assert.equal(pageContext("/project/BANK-A/deliverables/D4", "差距分析"), "交付管理 · 交付件 / 差距分析");
  assert.equal(pageContext("/project/BANK-A/deliverables/%E3%80%90x"), "交付管理 · 交付件");   // 不合规的段不带
  assert.equal(pageContext("/project/BANK-A/weird"), "驾驶舱");
  const long = pageContext("/project/BANK-A/deliverables/D4", "很".repeat(60));
  assert.ok(long.length <= 40 && long.startsWith("交付管理 · 交付件 / "));
  assert.equal(pageContext("/project/BANK-A/deliverables/D4", "差距【分析】\n"), "交付管理 · 交付件 / 差距分析");
  assert.match(pageContext("/project/BANK-A/n3-facts"), /^[\p{L}\p{N}_ /·～-]+$/u);   // 后端只收这些字符
});

test("同一项目同一会话：取最近一次对话，不按 Agent 挑（A63 不选 Agent）", () => {
  const convs = [{ id: 9, agent_code: "compliance-basis" }, { id: 7, agent_code: "consult-coordinator" }];
  assert.equal(pickConversation(convs).id, 9);
  assert.equal(pickConversation([]), null);
});

test("展开全屏：项目里带会话，不在项目里到公司知识问答", () => {
  assert.equal(advisorFullPath("BANK-A", 9), "/chat/BANK-A?c=9");
  assert.equal(advisorFullPath("BANK-A", null), "/chat/BANK-A");
  assert.equal(advisorFullPath(null), "/advisor");
});

test("待我处理只留本项目，带类别名，卡住的排后", () => {
  const d = {
    kinds: { confirmation: { name: "确认卡" }, deliverable_review: { name: "待签署" } },
    tasks: [
      { kind: "confirmation", ref_id: 1, title: "甲", project_code: "BANK-A", link: "/project/BANK-A", blocked: "等客户" },
      { kind: "deliverable_review", ref_id: 2, title: "乙", project_code: "BANK-A", link: "/project/BANK-A/deliverables/D4", blocked: "" },
      { kind: "confirmation", ref_id: 3, title: "丙", project_code: "GRID-B", link: "/project/GRID-B", blocked: "" },
    ],
  };
  const t = projectTodos(d, "BANK-A");
  assert.deepEqual(t.map((x) => x.title), ["乙", "甲"]);
  assert.equal(t[0].kindName, "待签署");
  assert.deepEqual(projectTodos(null, "BANK-A"), []);
});
