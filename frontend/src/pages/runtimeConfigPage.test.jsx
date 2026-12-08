// #969 AD20/AD23：运行层配置主显中文名、键名放悬停；页头不露内部工作项编号。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const REG = { sha: "abc", layers: [{ key: "runtime", items: [
  { key: "revise_max_rounds", value: 2, source: ".env", confirm: false, label: "一键修订最多轮数",
    desc: "机械问题自动修订的轮数上限，超出转人工", range: "整数，≥0，轮" },
] }] };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: { configRegistry: () => Promise.resolve(REG), runtimeVersions: () => Promise.resolve({ versions: [] }) },
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "adm" } }) }));

const { default: RuntimeConfig } = await import("./RuntimeConfig.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { act(() => root.unmount()); el.remove(); });

test("配置项主显中文名、说明与范围，键名在悬停里；页头无内部编号", async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter><RuntimeConfig /></MemoryRouter>);
  });
  const panel = el.querySelector('[aria-label="运行层配置"]');
  const cell = panel.querySelector("td[title='revise_max_rounds']");
  expect(cell.textContent).toContain("一键修订最多轮数");
  expect(cell.textContent).not.toContain("revise_max_rounds");
  expect(panel.textContent).toContain("整数，≥0，轮");
  expect(el.textContent).not.toMatch(/四期|G3/);
});
