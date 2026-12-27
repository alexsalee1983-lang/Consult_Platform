// 六期 #2163（总成 6.0 第 6 条）：低置信标签按批确认——勾选多条，按各条当前所选候选逐条挂上，一条失败不影响其他。虚拟条目。
import { act } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { mount, unmount } from "../testUtils.jsx";

const stub = {};
vi.mock("../api.js", async (orig) => (await import("../testUtils.jsx")).apiStub(orig, () => stub));
const { PoolTable } = await import("./PoolEntry.jsx");
afterEach(unmount);

const E = (i, cands) => ({ version_id: i, doc_id: `KB-00000${i}`, product: "SOC", title: `虚拟条目 ${i}`, candidates: cands });

test("低置信标签按批确认：按所选候选逐条挂上，结果成功 N · 失败 N，完成后通知重取", async () => {
  stub.kbLinkPoolItem = vi.fn((v) => (v === 3 ? Promise.reject(new Error("已出池")) : Promise.resolve({ ok: true })));
  const onDone = vi.fn();
  const c = await mount(<PoolTable entries={[E(1, ["SOC.MET.01", "SOC.MET.02"]), E(2, ["SOC.IR.01"]), E(3, ["SOC.IR.02"])]} onDone={onDone} />, { path: "/kb/card/low" });
  const sel = c.querySelector('select[aria-label="挂到控制项 KB-000001"]');
  await act(async () => { sel.value = "SOC.MET.02"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => { c.querySelector('[aria-label="全选当前筛选结果"]').click(); });
  const go = [...c.querySelectorAll('[aria-label="批量操作"] button')].find((b) => b.textContent.startsWith("按所选候选确认"));
  expect(go.textContent).toBe("按所选候选确认（3）");
  await act(async () => { go.click(); });
  expect(stub.kbLinkPoolItem.mock.calls).toEqual([[1, ["SOC.MET.02"]], [2, ["SOC.IR.01"]], [3, ["SOC.IR.02"]]]);
  expect(c.querySelector('[aria-label="批量操作"]').textContent).toContain("批量确认低置信标签：成功 2 · 失败 1");
  expect(onDone).toHaveBeenCalledTimes(1);
});
