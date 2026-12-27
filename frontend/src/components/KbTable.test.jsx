// 六期 #2163（总成 6.0 第 6 条 / 走查 C4）：知识中心公用列表组件——地址筛选回填、本地搜索耗时、分页 50 行、批量动作调用。
// 只用虚拟条目编号。
import { act } from "react";
import { Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { mount, unmount } from "../testUtils.jsx";
import KbTable, { useKbList } from "./KbTable.jsx";

afterEach(unmount);

const ROWS = Array.from({ length: 300 }, (_, i) => ({ id: `KB-${String(i + 1).padStart(6, "0")}`, title: i === 210 ? "虚拟 BANK-A 日志留存" : `虚拟条目 ${i + 1}`, wait: i % 3 === 0 }));
const FILTERS = [["all", "全部", () => true], ["wait", "待认可", (r) => r.wait]];

function Where() { const l = useLocation(); return <output aria-label="地址">{l.pathname + l.search}</output>; }
function Demo({ run, prefix = "" }) {
  const list = useKbList({ rows: ROWS, text: (r) => `${r.id} ${r.title}`, filters: FILTERS, prefix });
  return (
    <>
      <Where />
      <KbTable list={list} label="条目" rowKey={(r) => r.id} pickable={() => true} actions={["确认", "归档"]}
        search={{ label: "搜索条目", placeholder: "搜索" }} head={<><th>条目</th><th>标题</th></>}
        row={(r, pick) => <tr key={r.id}>{pick}<td>{r.id}</td><td>{r.title}</td></tr>}
        batch={({ ids, run: go, busy }) => (
          <button type="button" className="u-btn sm" disabled={busy}
            onClick={() => go("批量归档", ids.length, () => run(ids))}>归档</button>
        )} />
    </>
  );
}
const page = (path, run = vi.fn()) => mount(<Routes><Route path="*" element={<Demo run={run} />} /></Routes>, { path });
const where = (c) => c.querySelector('[aria-label="地址"]').textContent;
const ids = (c) => [...c.querySelectorAll('table[aria-label="条目"] tbody tr')].map((r) => r.cells[1].textContent);
const typeIn = (box, v) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(box, v);
  box.dispatchEvent(new Event("input", { bubbles: true }));
});
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith(t));

test("分页 50 行；翻页写进地址；带地址打开即回填筛选、搜索、页码", async () => {
  let c = await page("/kb/x");
  expect(ids(c).length).toBe(50);
  expect(c.querySelector('[aria-label="分页"]').textContent).toContain("第 1 / 6 页 · 共 300 条");
  await act(async () => { btn(c, "下一页").click(); });
  expect(where(c)).toBe("/kb/x?p=2");
  expect(ids(c)[0]).toBe("KB-000051");
  await act(async () => { btn(c, "待认可").click(); });
  expect(where(c)).toBe("/kb/x?f=wait");                       // 换筛选回第 1 页
  expect(c.querySelector('[aria-label="分页"]').textContent).toContain("共 100 条");
  unmount();
  c = await page("/kb/x?f=wait&q=%E8%99%9A%E6%8B%9F&p=2");      // 刷新 / 分享：同一状态
  expect(c.querySelector('[aria-label="搜索条目"]').value).toBe("虚拟");
  expect(btn(c, "待认可").getAttribute("aria-pressed")).toBe("true");
  expect(c.querySelector('[aria-label="分页"]').textContent).toContain("第 2 / 2 页 · 共 100 条");
  expect(ids(c)[0]).toBe("KB-000151");
});

test("搜索：300 行本地索引，敲一次键到表格更新 ≤100ms，写进地址并回到第 1 页", async () => {
  const c = await page("/kb/x?p=3");
  const box = c.querySelector('[aria-label="搜索条目"]');
  await typeIn(box, "bank");                                   // 预热一次（首轮编译不计）
  await typeIn(box, "");
  const t0 = performance.now();
  await typeIn(box, "bank-a 日志");
  const ms = performance.now() - t0;
  expect(ids(c)).toEqual(["KB-000211"]);
  expect(ms).toBeLessThanOrEqual(100);
  expect(decodeURIComponent(where(c))).toBe("/kb/x?q=bank-a 日志".replace(" ", "+"));
});

test("批量条：没选时动作置灰常驻；选中后按钮调批量函数，结果“成功 N · 失败 N”，清选择", async () => {
  const run = vi.fn(async (x) => ({ ok: x.length - 1, fail: ["KB-000002（已不是候选）"] }));
  const c = await page("/kb/x", run);
  const bar = () => c.querySelector('[aria-label="批量操作"]');
  expect(bar()).toBeNull();                                     // F.5：选中 ≥1 才出批量操作条
  const idle = c.querySelector('[aria-label="批量条"]');
  expect(idle.textContent).toContain("已选 0 项");
  expect(btn(idle, "归档").disabled).toBe(true);
  await act(async () => { c.querySelector('input[aria-label="选择 KB-000001"]').click(); });
  await act(async () => { c.querySelector('input[aria-label="选择 KB-000002"]').click(); });
  expect(bar().textContent).toContain("已选 2 项");
  await act(async () => { btn(bar(), "归档").click(); });
  expect(run).toHaveBeenCalledWith(["KB-000001", "KB-000002"]);
  expect(bar().textContent).toContain("批量归档：成功 1 · 失败 1");
  expect(c.querySelector('input[aria-label="选择 KB-000001"]').checked).toBe(false);
});

test("全选 = 当前筛选结果（F.5），不只本页", async () => {
  const run = vi.fn(async (x) => ({ ok: x.length }));
  const c = await page("/kb/x?q=KB-0000", run);                  // 命中 KB-000001～KB-000099 共 99 条，两页
  await act(async () => { c.querySelector('[aria-label="全选当前筛选结果"]').click(); });
  expect(c.querySelector('[aria-label="批量操作"]').textContent).toContain("已选 99 项");
});
