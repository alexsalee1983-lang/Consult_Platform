// 六期 A139 左栏 v3（总成 2.1，示意 52）：五块按角色、账户区菜单、面包屑
import { test } from "node:test";
import assert from "node:assert/strict";
import { ACCOUNT_ICON, accountItems, crumbs, navActive, navGroups, RAIL_ICONS } from "./nav.js";
import { stepName } from "./cockpit/navTree.js";

const u = (...roles) => ({ username: "u1", roles });
const flat = (user) => navGroups(user, 0).map((g) => [g.name, g.items.map((it) => it.label)]);

test("A139 → issue 2071 左栏五块：业务负责人有我的任务、我的项目三项（60-v10）、知识中心 4 项、系统两项", () => {
  assert.deepEqual(flat(u("consultant", "project_lead")), [
    ["我的任务", ["我的任务"]],
    ["我的项目", ["项目列表", "项目总览", "资料删除"]],
    ["知识中心", ["知识全景", "健康总览", "缺口与补齐", "投料箱"]],
    ["系统", ["指标看板", "质量事件"]],
  ]);
});

test("A139 顾问：知识全景、投料箱；没有系统块，看不到指标看板、质量事件", () => {
  const g = flat(u("consultant"));
  assert.deepEqual(g, [["我的任务", ["我的任务"]], ["我的项目", ["项目列表"]], ["知识中心", ["知识全景", "健康总览", "投料箱"]]]);
  assert.ok(!JSON.stringify(g).includes("指标看板") && !JSON.stringify(g).includes("质量事件"));
});

test("A139 知识专家、知识管理员、审计员、系统管理员按角色表", () => {
  assert.deepEqual(flat(u("knowledge_expert")), [["我的任务", ["我的任务"]], ["知识中心", ["知识全景", "健康总览", "缺口与补齐", "投料箱"]]]);
  assert.deepEqual(flat(u("knowledge_admin")), [["我的任务", ["我的任务"]], ["知识中心", ["知识全景", "健康总览", "缺口与补齐", "投料箱"]], ["系统", ["知识运营"]]]);
  assert.deepEqual(flat(u("security_auditor")), [["系统", ["审计日志", "资料删除（只读）"]]]);
  assert.deepEqual(flat(u("sys_admin")), [["我的任务", ["我的任务"]], ["系统", ["平台管理"]]]);
});

test("A139 左栏不再有运行与审计中转、设置；项目总览、资料删除只给业务负责人（issue 2071）", () => {
  for (const r of [["consultant", "project_lead"], ["consultant"], ["knowledge_admin"], ["sys_admin"]]) {
    const s = JSON.stringify(flat(u(...r)));
    assert.ok(!/运行与审计|"设置"/.test(s), s);
    assert.equal(/项目总览|"资料删除"/.test(s), r.includes("project_lead"), s);
  }
  const ld = navGroups(u("project_lead"), 0).find((g) => g.key === "proj");
  assert.deepEqual(ld.items.map((it) => it.to), ["/projects", "/portfolio", "/deletions"]);
  assert.equal(ld.cap, true);
});

test("A139 账户区菜单按角色：人人个人设置；负责人加规则与阈值、保留期", () => {
  const labels = (user) => accountItems(user).map((x) => x.label);
  assert.deepEqual(labels(u("consultant")), ["个人设置"]);
  assert.deepEqual(labels(u("consultant", "project_lead")), ["个人设置", "规则与阈值", "保留期"]);
  assert.deepEqual(labels(u("security_auditor")), ["个人设置"]);
  assert.deepEqual(labels(u("knowledge_admin")), ["个人设置", "规则与阈值"]);
  assert.equal(accountItems(u("consultant")).at(0).to, "/settings");
});

// 六期 A136（总成 2.3，54-v4 acc54）：规则与阈值直达规则页；保留期跳到 规则与阈值›交付规则（不再落到删除队列）
test("A136 账户区：规则与阈值直达知识规则页签，保留期跳交付规则页签；项目经理只读也能看到保留期", () => {
  const items = (user) => Object.fromEntries(accountItems(user).map((x) => [x.label, x]));
  const ld = items(u("consultant", "project_lead"));
  assert.equal(ld["规则与阈值"].to, "/settings/rules?tab=kb");
  assert.equal(ld["保留期"].to, "/settings/rules?tab=dlv");
  assert.match(ld["保留期"].desc, /交付规则.*审批/);
  const pm = items({ ...u("consultant"), managesProjects: true });
  assert.deepEqual(Object.keys(pm), ["个人设置", "规则与阈值", "保留期"]);
  assert.match(pm["保留期"].desc, /只读/);
  assert.ok(!("保留期" in items(u("knowledge_admin"))));
});

test("A139/A127 面包屑：我的项目 / 项目 / 当前页（驾驶舱、节点 › 子项、交付管理），每段可点，不显示内部编号", () => {
  assert.deepEqual(crumbs("/project/BANK-A"), [
    { label: "我的项目", to: "/projects" }, { label: "BANK-A", to: "/project/BANK-A", project: true }, { label: "驾驶舱", to: "/project/BANK-A" }]);
  assert.deepEqual(crumbs("/project/BANK-A/n2-run").at(-1), { label: "现场访谈 › 现场调研", to: "/project/BANK-A/n2-run" });
  assert.equal(crumbs("/project/BANK-A/settings").at(-1).label, "交付设置");
  assert.deepEqual(crumbs("/project/BANK-A/n3-report").at(-1), { label: stepName("n3-report"), to: "/project/BANK-A/n3-report" });
  // #1236：独立交付件页下线（旧地址转工序页工作台），面包屑只到 交付管理 › 交付件
  assert.deepEqual(crumbs("/project/BANK-A/deliverables/D4").slice(2), [{ label: "交付管理 › 交付件", to: "/project/BANK-A/docs" }]);
  assert.deepEqual(crumbs("/chat/GRID-B"), []);   // #1236：全屏对话页下线，旧地址转驾驶舱开抽屉
  assert.deepEqual(crumbs("/my-tasks"), []);
});

// 六期 A124（示意 54-v4）：图标一图一义——全局导航、项目栏、账户区的图标两两不重复；
// 只有一项的分组（我的任务、我的项目）分组图标与该项共用
test("A124 图标一图一义：全部角色合起来，入口图标两两不重复", () => {
  const all = u("consultant", "project_lead", "knowledge_expert", "knowledge_admin", "security_auditor", "sys_admin");
  const seen = new Map();
  const put = (icon, what) => {
    assert.ok(icon, `${what} 没有图标`);
    assert.ok(!seen.has(icon) || seen.get(icon) === what, `图标 ${icon} 同时表示 ${seen.get(icon)} 和 ${what}`);
    seen.set(icon, what);
  };
  for (const g of navGroups(all, 0)) {
    for (const it of g.items) put(it.icon, it.label.replace("（只读）", ""));   // 资料删除：负责人与审计员（只读）是同一页
    if (g.items[0]?.icon === g.icon) continue;   // 分组图标与首项共用（我的任务；issue 2071 起我的项目首项“项目列表”，60-v10 同图）
    put(g.icon, `分组 ${g.name}`);
  }
  for (const [k, icon] of Object.entries(RAIL_ICONS)) put(icon, `项目栏 ${k}`);
  put(ACCOUNT_ICON, "账户区");
});

test("知识运营直达第一个页签（知识管理员 = 入库批次，issue 1586），不经 /system（兼任负责人时不会被带去指标看板）", () => {
  const items = navGroups(u("project_lead", "knowledge_admin"), 0).flatMap((g) => g.items);
  assert.equal(items.find((it) => it.label === "知识运营").to, "/kb/batches");
});

// #1198（#1194 中-4、低-5）：质量事件带未关闭数角标（总成 v2 表“质量事件（带未关闭数）”）；系统块第二个及以后页签左栏仍高亮
test("1198 质量事件未关闭数角标", () => {
  const sys = (n) => navGroups(u("consultant", "project_lead"), null, n).find((g) => g.key === "sys").items;
  assert.equal(sys(3).find((it) => it.label === "质量事件").badge, 3);
  assert.equal(sys(undefined).find((it) => it.label === "质量事件").badge, 0);
  assert.equal(sys(3).find((it) => it.label === "指标看板").badge, undefined);
});

test("1198 系统块页签：进第二个及以后页签，所属左栏项仍算当前", () => {
  const item = (user, label) => navGroups(user, null).flatMap((g) => g.items).find((it) => it.label === label);
  const adm = item(u("sys_admin"), "平台管理");
  for (const p of ["/admin/users", "/admin/models", "/admin/runtime-config", "/admin/status"]) assert.ok(navActive(adm, p), p);
  const ops = item(u("knowledge_admin"), "知识运营");
  for (const p of ["/kb/sources", "/kb/batches", "/kb/poison", "/kb/ops/metrics"]) assert.ok(navActive(ops, p), p);
  assert.ok(!navActive(ops, "/kb/health"));
  const aud = item(u("security_auditor"), "审计日志");
  assert.ok(navActive(aud, "/audit") && navActive(aud, "/audit/deletion-records"));
  // 资料删除（只读）页只高亮自己，不连带审计日志（最长匹配的一项才算当前页）
  const all = navGroups(u("security_auditor"), 0).flatMap((g) => g.items);
  const del = all.find((it) => it.label === "资料删除（只读）");
  assert.ok(del && navActive(del, "/audit/deletions", all) && !navActive(aud, "/audit/deletions", all));
  assert.ok(navActive(aud, "/audit/deletion-records", all));
  assert.ok(!navActive(adm, "/administrator"));
  const q = item(u("consultant", "project_lead"), "质量事件");
  assert.ok(navActive(q, "/quality-incidents") && !navActive(q, "/indicators"));
});
