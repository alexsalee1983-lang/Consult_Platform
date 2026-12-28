// 六期 issue 2351（12-29 综合诊断第 10 条）：交付链无死路不变式·前端（页面动作）
// 后端 tests/test_chain_no_deadend.py 管配置与状态机，并保证 chainProducts.json 与产品配置一致；
// 这里对 5 个产品的全部交付件，把交付件页“现在要你做”（delivModes.nowTodos）在各状态下的动作走一遍：
// 没签署的交付件，顾问或项目经理总有一个能点的动作（或由平台在生成、在评审）；待签署时项目经理一定有签署出口。
import { expect, test } from "vitest";
import products from "./chainProducts.json";
import { nowTodos } from "./delivModes.js";

// 后端 quality.gate / freeze.reasons / card_model.gate_reasons 的门禁理由（取各类一条）
const REASONS = [
  "第 2 章还没有正文",
  "正文引用了不能使用的证据 E-03（仅现场使用），删去后重新评审",
  "正文引用的知识库条目已下线或依据已废止：K-1，改正后重新评审",
  "第 1 章因上游变更需更新，复核改写后重新评审",
  "第 1 章还有“待更正”标记，按现行依据改写受影响段落并删去标记后重新评审",
  "上游 D4 还有 1 条客户意见未处理完（含已采纳待修订），处理后才能签署 D5",
  "有上游改动的影响卡未处理：选择刷新或保持后再签署",
  "还没有完成的质量评审",
  "质量评审进行中，完成后自动刷新",
  "质量评审针对 v1，交付件已改到 v2，请重新评审",
  "平台规则判出 1 项阻断问题，修改后重新评审",
  "评审 Agent 提出 1 项阻断问题未处理：修改后重新评审，或由项目经理写理由驳回",
  "评审有 2 项“重要”问题：D3 只读，须重新生成后重新评审再签，不能带“重要”项签署",
  "还有 1 张影响正文的待确认卡未处理（方案取舍）：确认，或写理由不采纳后才能提交签署",
];
const SECTIONS = [{ seq: 1 }, { seq: 2 }];

// 一个状态下两个角色的动作；返回死路说明，空串 = 无死路
function deadEnd(rows, { status, producer, sections }) {
  if (status === "signed") return "";
  const live = (r) => !r.wait;
  const all = [...rows.member, ...rows.manager];
  if (!sections && producer !== "form") return "";   // 程序生成、交付链在跑：等平台起草，后端已查产出路径
  if (!all.some(live)) return "顾问和项目经理都只有灰色等待，没有能点的动作";
  if (status === "review" && !rows.manager.some((r) => r.act === "sign")) return "待签署但项目经理没有签署出口";
  return "";
}

function states(edit) {
  const out = [];
  for (const sections of [[], SECTIONS]) {
    for (const status of ["not_started", "drafting", "review"]) {
      if (!sections.length && status === "review") continue;
      for (const reasons of [[], ...REASONS.map((r) => [r])]) {
        if (status === "review" && reasons.length) continue;   // 门禁全过才能提交签署
        for (const cards of [0, 2]) {
          for (const merged of [false, true]) {
            const so = { status, gate: !reasons.length, reasons, merged, merged_ready: merged && !reasons.length };
            out.push({ d: { status, sections }, so, cards, edit, form: { writable: true } });
          }
        }
      }
    }
  }
  return out;
}

test("chainProducts.json 覆盖 5 个产品的全部交付件（D1 到 D8），且每件都有产出路径", () => {
  expect(Object.keys(products).sort()).toEqual(["DSM", "IRE", "ISO", "NSG", "SOC"]);
  for (const list of Object.values(products)) {
    expect(list.map((d) => d.code)).toEqual(["D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8"]);
    for (const d of list) expect(d.producer).toMatch(/^(form|program|chain:\w+)$/);
  }
});

test("5 个产品全部交付件：交付件页各状态下都没有死路", () => {
  const bad = [];
  let n = 0;
  for (const [prod, list] of Object.entries(products)) {
    for (const dl of list) {
      for (const s of states(dl.edit)) {
        const rows = { member: nowTodos({ ...s, isManager: false }), manager: nowTodos({ ...s, isManager: true }) };
        const why = deadEnd(rows, { status: s.so.status, producer: dl.producer, sections: s.d.sections.length });
        n += 1;
        if (why) bad.push(`${prod} ${dl.code} ${s.so.status} ${s.so.reasons.join("") || "门禁通过"}：${why}`);
      }
    }
  }
  expect(n).toBeGreaterThan(1000);
  expect(bad).toEqual([]);
});

test("每条门禁理由在页面上都成一行：能点或写明去处，不会被吞掉", () => {
  for (const r of REASONS) {
    for (const isManager of [false, true]) {
      const rows = nowTodos({ d: { status: "drafting", sections: SECTIONS }, so: { status: "drafting", gate: false, reasons: [r] },
        cards: /影响正文/.test(r) ? 1 : 0, edit: "doc", isManager });
      const hit = rows.find((x) => x.text === r || (x.key === "cards" && /影响正文/.test(r)));
      expect(hit, `${r}（${isManager ? "项目经理" : "顾问"}）`).toBeTruthy();
    }
  }
});

test("故意造的死路被拦下", () => {
  const wait = [{ key: "x", wait: true, text: "等待" }];
  expect(deadEnd({ member: wait, manager: wait }, { status: "drafting", producer: "chain:draft", sections: 2 }))
    .toMatch(/没有能点的动作/);
  expect(deadEnd({ member: wait, manager: [{ key: "y", text: "看一遍" }] }, { status: "review", producer: "form", sections: 2 }))
    .toMatch(/没有签署出口/);
  expect(deadEnd({ member: [], manager: [] }, { status: "not_started", producer: "form", sections: 0 }))
    .toMatch(/没有能点的动作/);
});
