// 六期 A180（55-v3 首页 C 页签）：问候、计数、本周完成环、按项目的待我确认、下次会议——纯函数
import assert from "node:assert/strict";
import { test } from "node:test";
import { confirmByProject, dayLabel, greeting, layerCount, nextMeetings, pageCounts, weekKey } from "./view.js";

test("问候按时段", () => {
  assert.equal(greeting(8), "早上好");
  assert.equal(greeting(14), "下午好");
  assert.equal(greeting(20), "晚上好");
  assert.equal(greeting(2), "夜深了");
});

test("日期与周键（周一起算）", () => {
  const d = new Date(2027, 0, 8);          // 2027-01-08 周五
  assert.equal(dayLabel(d), "1 月 8 日 周五");
  assert.equal(weekKey(d), "2027-01-04");
  assert.equal(weekKey(new Date(2027, 0, 10)), "2027-01-04");   // 周日仍属本周
  assert.equal(weekKey(new Date(2027, 0, 11)), "2027-01-11");
});

test("三层计数只算本人可处理的卡", () => {
  const ts = [{ layer: "today" }, { layer: "today" }, { layer: "week" }, { layer: "wait" }, { layer: "today", blocked: true }, {}];
  assert.deepEqual(layerCount(ts), { today: 2, week: 2, wait: 1 });
});

test("issue 1999：计数取后端全量；分页计数未上线时退回 layers 计数，本周已完成无真数为 null", () => {
  const ts = [{ layer: "today", overdue: true }, { layer: "week" }];
  assert.deepEqual(pageCounts({ tasks: ts, counts: { today: 9, week: 8, later: 7, overdue: 3, done_this_week: 14 } }),
    { today: 9, week: 8, later: 7, overdue: 3, done: 14 });
  assert.deepEqual(pageCounts({ tasks: ts, layers: { today: { count: 5 }, week: { count: 4 }, wait: { count: 2 } } }),
    { today: 5, week: 4, later: 2, overdue: 1, done: null });
  assert.equal(weekKey(new Date(2027, 0, 8)), "2027-01-04");
});

test("待我确认按项目归并：只取项目侧签署与确认，按件数排", () => {
  const ts = [
    { domain: "project", group: "sign", project_code: "MFG-C", title: "接口人名单" },
    { domain: "project", group: "sign", project_code: "BANK-A", title: "评审意见" },
    { domain: "project", group: "sign", project_code: "BANK-A", title: "事实清单" },
    { domain: "project", group: "material", project_code: "BANK-A", title: "补资料" },
    { domain: "knowledge", group: "sign", project_code: "", title: "知识" },
  ];
  assert.deepEqual(confirmByProject(ts), [{ code: "BANK-A", n: 2, titles: ["评审意见", "事实清单"] },
    { code: "MFG-C", n: 1, titles: ["接口人名单"] }]);
});

test("下次会议：过去的不列，今天的标临近", () => {
  const xs = nextMeetings([{ date: "2027-01-12" }, { date: "2027-01-07" }, { date: "2027-01-08" }], "2027-01-08");
  assert.deepEqual(xs.map((m) => [m.date, m.soon]), [["2027-01-08", true], ["2027-01-12", false]]);
});
