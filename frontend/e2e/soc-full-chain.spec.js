// 六期 issue 1930（收口第 3 道，docs/项目交付开发计划.md 第四节）：SOC 虚拟项目 立项 → 各工序页 → 交付件导出 → 收尾四步 → 处置完成，
// 浏览器全链回归。只用虚拟客户 BANK-A 的新代号（BANK-xxxxxx，每次新建），模拟模型（compose --profile mock-llm），不接真实模型。
//
// 账号（复用 e2e/accounts.js 与 #1855 种子账号，不改库授角色）：
//   业务负责人：TEST_ACCOUNT_LEAD_*，没配时用后端种子账号同名变量 TEST_LEAD_USERNAME / _PASSWORD / _TOTP_SECRET
//   第二位业务负责人（处置终确认，发起人不能自己终确认）：TEST_ACCOUNT_LEAD2_* 或 TEST_LEAD2_*，必需，缺了直接报错（不记缺口）
//   issue 2029：立项后在 交付设置 › 团队与转交 把第二位业务负责人加为项目经理；交付件正文由业务负责人手填，
//   写签分离（quality.section_conflicts）要另一位项目经理逐章“复核通过”后，业务负责人才能签。第二位只登录一次，全程复用。
// 没配业务负责人整份 skip（CI compose 冒烟只配顾问账号，所以 CI 里不跑；测试机攒批跑）。
//
// 判定：每页打开是硬断言（不被弹回、无错误态、无 5xx、有标题）；页内动作走不通记“缺口”并用 expect.soft 判失败（已无已知缺口豁免，新缺口另开 issue），
// 继续往下走，一次跑完列出全部缺口。结果落 e2e/out/soc-full-chain.json（已 gitignore）。
// 运行：npx playwright test e2e/soc-full-chain.spec.js --workers=1
// 按关口分段（PR 1963 第 13 轮最终版）：E2E_SEG 选段，逗号分隔，默认 1,2,3,4 全跑。
//   段1 立项→关口 0；段2 启动会→关口 ①（含 D1）；段3 现场调研→回收完成关口；段4 中期汇报（D3/D4）→签署导出→收尾→处置完成。
//   不从段1 起跑时必须给 E2E_SOC_CODE：一个已走到前一关口的虚拟项目（上一轮全链或分段跑留下的），第二位业务负责人已是项目经理。
//   例：E2E_SEG=4 E2E_SOC_CODE=BANK-XXXXXX npx playwright test e2e/soc-full-chain.spec.js --workers=1
//   或用 e2e-seed 现造（issue 2138，A256）：设 E2E_SEED_CMD 为后端造数命令前缀，不给 E2E_SOC_CODE 时按起跑段造到前一关口
//   （段2→gate0，段3→gate1，段4→collect），取输出 JSON 的 project 当代号，再把第二位业务负责人加为项目经理。
//   例：E2E_SEG=4 E2E_SEED_CMD="docker compose exec -T backend python -m app.cli e2e-seed" npx playwright test e2e/soc-full-chain.spec.js --workers=1
// 前置：调研题库须已导入（后端容器里 survey-import knowledge/question_bank/*.yaml），没导入时段1 后／起跑前直接报错，不记缺口。
import { execSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { account, login } from "./accounts.js";
import { errorState } from "./sop/cases.js";

const env = process.env;
const seedEnv = (k) => ({ [`TEST_ACCOUNT_${k}_USERNAME`]: env[`TEST_${k}_USERNAME`], [`TEST_ACCOUNT_${k}_PASSWORD`]: env[`TEST_${k}_PASSWORD`],
  [`TEST_ACCOUNT_${k}_TOTP_SECRET`]: env[`TEST_${k}_TOTP_SECRET`] });
const LEAD = account("LEAD") || account("LEAD", seedEnv("LEAD"));
const LEAD2 = account("LEAD2") || account("LEAD2", seedEnv("LEAD2"));
let CODE = env.E2E_SOC_CODE || `BANK-${Date.now().toString(36).slice(-6).toUpperCase()}`;   // 项目代号须合 ^[A-Z]{2,8}-[A-Z0-9]{1,6}$（configs.py），只能一个连字符
const OUT = join(dirname(fileURLToPath(import.meta.url)), "out", "soc-full-chain.json");
const TODAY = new Date().toISOString().slice(0, 10);
const SEG = new Set((env.E2E_SEG || "1,2,3,4").split(",").map((x) => x.trim()).filter(Boolean));
const PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";   // 1×1 签字页图片（图片不解析内容）
// 第 14 轮缺口 22/23：后端按 sha256 去重签字页（client_docs 409“这份签字页已经登记过”），每份签字页在 IEND 后追加标签，字节各不相同
const CODE_SALT = Date.now().toString(36);
const png = (tag) => Buffer.concat([Buffer.from(PNG, "base64"), Buffer.from(`${tag}-${CODE_SALT}`, "utf-8")]);
const P = (seg, q = "") => `/project/${encodeURIComponent(CODE)}/${seg}${q}`;

test("SOC 虚拟项目全链：立项 → 工序页 → 导出 → 收尾四步 → 处置完成", async ({ browser }) => {
  test.skip(!LEAD, "未配置业务负责人账号（TEST_ACCOUNT_LEAD_* 或 TEST_LEAD_*），跳过");
  if (!LEAD2) throw new Error("未配置第二位业务负责人账号（TEST_ACCOUNT_LEAD2_* 或 TEST_LEAD2_*），处置终确认无法执行");
  if ([...SEG].some((x) => !["1", "2", "3", "4"].includes(x))) throw new Error(`E2E_SEG 只能是 1～4 的逗号列表：${env.E2E_SEG}`);
  if (!SEG.has("1") && !env.E2E_SOC_CODE && !env.E2E_SEED_CMD) throw new Error("不从段1 起跑时须设 E2E_SOC_CODE（已走到前一关口的虚拟项目代号）或 E2E_SEED_CMD（e2e-seed 现造）");
  const seeded = !SEG.has("1") && !env.E2E_SOC_CODE;
  if (seeded) {   // 造数失败是环境前置，直接报错不记缺口
    const stage = { 2: "gate0", 3: "gate1", 4: "collect" }[Math.min(...[...SEG].map(Number))];
    let out;
    try {
      out = execSync(`${env.E2E_SEED_CMD} --product SOC --stage ${stage} --manager ${LEAD.user} --lead ${LEAD.user}`, { encoding: "utf8", timeout: 10 * 60 * 1000 });
    } catch (e) { out = String(e.stdout || ""); if (!out.trim()) throw new Error(`e2e-seed ${stage} 执行失败：${String(e.stderr || e).slice(0, 300)}`, { cause: e }); }
    const res = JSON.parse(out.trim().split(/\r?\n/).pop());
    if (!res.ok) throw new Error(`e2e-seed ${stage} 停在 ${res.step}：${res.reason}`);
    CODE = res.project;
  }
  test.setTimeout(60 * 60 * 1000);   // 第 3 轮 45 分钟在终确认前超时
  const rows = [], gaps = [];
  const page = await browser.newPage();
  page.on("pageerror", (e) => gaps.push({ step: "未捕获异常", reason: String(e).slice(0, 200) }));
  await login(page, LEAD, expect);
  let page2 = null;   // 第二位业务负责人：只登录一次（TOTP 每步只能用一次），复核与终确认共用
  const lead2Page = async () => {
    if (!page2) { page2 = await browser.newPage(); await login(page2, LEAD2, expect); }
    return page2;
  };
  // 交付件签署状态（门禁、写签分离、可复核的章按请求人身份算）
  const signoff = async (d, pg = page) => {
    const r = await pg.request.get(`/api/projects/${encodeURIComponent(CODE)}/deliverables/${d}/signoff`);
    if (!r.ok()) throw new Error(`${d} 签署状态接口 ${r.status()}`);
    return r.json();
  };
  // 交付件本身（改法 edit、状态、章节）：大纲与程序生成按落库的章数硬断言
  const deliv = async (d) => {
    const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/deliverables/${d}`);
    if (!r.ok()) throw new Error(`${d} 交付件接口 ${r.status()}`);
    return r.json();
  };
  const chapters = async (d) => ((await deliv(d)).sections || []).length;

  const btn = (name, root = page) => root.getByRole("button", { name, exact: true });
  const okDialog = async () => page.locator("dialog[open] .confirm-ok").click();
  // 打开一页：硬断言
  const open = async (route) => {
    const bad = [];
    const onResp = (r) => r.url().includes("/api/") && r.status() >= 500 && bad.push(`${r.status()} ${new URL(r.url()).pathname}`);
    page.on("response", onResp);
    const t0 = Date.now();
    await page.goto(route);
    await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
    page.off("response", onResp);
    const path = new URL(page.url()).pathname;
    expect(path, `${route} 被弹回`).not.toMatch(/^\/login/);
    expect(path, `${route} 被兜底路由弹回`).not.toBe("/");
    await expect(errorState(page), `${route} 出现错误态`).toHaveCount(0);
    expect(bad, `${route} 接口 5xx`).toEqual([]);
    // 交付件/启动材料页的页面标题是 h2（样式类 h1），故 h1、h2 任一即可
    await expect(page.getByRole("heading", { level: 1 }).or(page.getByRole("heading", { level: 2 })).first(), `${route} 没有标题`).toBeVisible();
    rows.push({ route, ms: Date.now() - t0 });
  };
  // 页内动作：走不通记缺口并判失败（expect.soft，继续往下走）
  const act = async (step, fn) => {
    try {
      await fn();
      rows.push({ step, ok: true });
    } catch (e) {
      // Playwright 断言的 message 是多行，“｜未满足：…”拼在最后；只取首行会丢原因（PR 1963 r14 缺口 3），把带“｜”的那段接回来
      const lines = String(e.message || e).split("\n"), tail = lines.slice(1).find((l) => l.includes("｜"));
      const reason = (lines[0].includes("｜") || !tail ? lines[0] : lines[0] + tail.slice(tail.indexOf("｜"))).slice(0, 300);
      gaps.push({ step, route: new URL(page.url()).pathname + new URL(page.url()).search, reason });
      expect.soft(false, `${step} 走不通：${reason}`).toBe(true);
    }
  };
  // 按钮在且可点才点；不在或灰着抛出原因（act 记缺口）
  const click = async (locator, what) => {
    await expect(locator, `${what} 不在页面上`).toBeVisible({ timeout: 10000 });
    await expect(locator, `${what} 灰着（前置条件未满足）`).toBeEnabled({ timeout: 10000 });
    await locator.click();
    await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
  };
  const noAlert = async (what) => {
    const a = page.getByRole("alert");
    if (await a.count()) throw new Error(`${what} 报错：${(await a.first().innerText()).slice(0, 120)}`);
  };

  // 分段：没选的段不跑，只记一行“未选”
  const seg = async (n, title, fn) => {
    if (!SEG.has(n)) { rows.push({ step: title, skipped: `段${n}未选` }); return; }
    await test.step(`段${n} ${title}`, fn);
  };
  // 前置硬检查：调研题库没导入时 D2 调研包永远“生成中”，后面全是假缺口
  const surveyBank = async () => {
    const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/survey/questions`);
    expect(r.ok(), `调研题目接口 ${r.status()}（项目 ${CODE} 不存在或不是成员？）`).toBe(true);
    expect((await r.json()).length, "调研题库为空：先在后端容器跑 survey-import knowledge/question_bank/*.yaml").toBeGreaterThan(0);
  };
  // 段1 立项后、或 e2e-seed 现造后：第二位业务负责人加为项目经理（e2e-seed 只登记项目经理一人）
  const addLead2 = () => act("团队：把第二位业务负责人加为项目经理", async () => {
    await open(P("settings", "?tab=team"));
    const box = page.getByRole("region", { name: "项目成员" });
    const listed = box.locator("ul.lst").first().getByText(LEAD2.user, { exact: true });
    if (await listed.count()) return;
    await box.getByLabel(/筛选同事/).fill(LEAD2.user);
    const pick = box.getByRole("list", { name: "可添加的同事" }).getByRole("listitem").filter({ hasText: LEAD2.user }).getByRole("checkbox");
    await expect(pick, `可添加的同事里没有 ${LEAD2.user}`).toHaveCount(1, { timeout: 10000 });
    await pick.check();
    await box.getByLabel("新成员的项目身份").selectOption("manager");
    await click(box.getByRole("button", { name: "添加选中的 1 人为项目经理", exact: true }), "添加为项目经理");
    await noAlert("添加项目经理");
    await expect(listed, "添加后成员列表里没有第二位业务负责人").toBeVisible({ timeout: 10000 });
  });
  try {
    if (!SEG.has("1")) await surveyBank();
    if (seeded) await addLead2();
    // ── n0 立项 ──
    await seg("1", "立项：新建项目（SOC · 标准保护 · 银行/金融）", async () => {
      await open("/projects?new=1");
      const form = page.getByRole("region", { name: "新建项目" });
      await form.getByLabel(/项目代号/).fill(CODE);
      const prod = form.getByLabel("服务产品");
      const soc = await prod.locator("option").filter({ hasText: /^SOC · / }).first().getAttribute("value");
      await prod.selectOption(soc);
      await form.getByLabel(/^标准保护/).check();
      await form.locator("select").and(form.getByLabel("行业")).selectOption("银行/金融");   // 模块勾选“行业监管专项”也含“行业”，限定 select
      await btn("创建并进入项目", form).click();
      // issue 2013：立项三页并入项目全景，新建后落到 全景 › 合同包（第 2 步）
      await expect(page).toHaveURL(new RegExp(`/project/${CODE}/p0-facts[?]view=contract&new=1`), { timeout: 20000 });
      await surveyBank();
    });

    await seg("1", "立项 › 合同：手填要点卡、核对完成、登记授权、锁定", async () => {
      await open(P("p0-facts", "?view=contract"));
      await act("合同要点卡手填", async () => {
        const blank = btn("没有文件，手填");
        if (await blank.count()) await blank.click();
        const card = page.getByRole("table").filter({ has: page.locator("textarea") }).first();
        for (const t of await card.locator("textarea").all()) if (!(await t.inputValue())) await t.fill("演示：按虚拟项目约定 [推断]");
        for (const s of await card.locator("select").all()) {
          const v = await s.locator("option").evaluateAll((os) => os.map((o) => o.value).filter(Boolean));
          if (v.length && !(await s.inputValue())) await s.selectOption(v[0]);
        }
        await click(btn("核对完成"), "核对完成");
        await noAlert("核对完成");
      });
      // issue 2075：关口 ① 要求必签授权都签回（标准保护 annex3 + annex1），逐类登记，不只登记默认第一类
      await act("登记授权", async () => {
        const kinds = await page.getByLabel("授权类型").locator("option").evaluateAll((os) => os.map((o) => o.value).filter(Boolean));
        if (!kinds.length) throw new Error("授权类型下拉里没有可登记的类型");
        for (const k of kinds) {
          await page.getByLabel("授权类型").selectOption(k);
          await page.getByLabel("授权状态").selectOption("signed");
          await page.getByLabel("签署日期").fill(TODAY);
          await click(btn("登记"), `登记授权 ${k}`);
          await noAlert(`登记授权 ${k}`);
        }
      });
      await act("核对完成并锁定", async () => {
        await open(P("p0-facts", "?view=contract"));
        const lock = btn("核对完成并锁定");   // issue 2013 后合同包不再单独锁定（启动会确认单签回即锁定范围基线），按钮在才点
        if (!(await lock.count())) return;
        await click(lock, "核对完成并锁定");
        await noAlert("锁定");
      });
    });

    await seg("1", "立项 › 全景 / 团队 / 预检", async () => {
      await open(P("p0-facts"));
      await act("全景缺口逐项“不需要”", async () => {
        const pending = page.locator('button[aria-pressed="false"]').filter({ hasText: /^不需要$/ });
        for (let i = 0; i < 200 && await pending.count(); i += 1) {   // SOC 全景缺口可能多于 20 项，上限放宽
          await pending.first().click();
          await page.locator('input[aria-label$="不需要的理由"]').fill("虚拟项目演示不涉及");
          await btn("标为不适用").click();   // issue 2218 后全景缺口只剩 pending / gap_na
          await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
        }
      });
      // 有“来不及补”的章时关口 0 须业务负责人在取舍卡上拍板才放行（gate0.py 规则②）：先去知识预检拍板，没有取舍卡就跳过
      await act("知识取舍拍板", async () => {
        await open(P("p0-facts", "?view=kb"));
        const card = page.locator('section[aria-label="知识取舍"]');
        if (!(await card.count())) return;
        const opts = card.locator("button.u-btn");
        if (await opts.count()) { await opts.first().click(); await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {}); }
        await noAlert("知识取舍拍板");
        await open(P("p0-facts"));
      });
      await act("关口 0 放行", async () => {
        await open(P("p0-facts"));
        try { await click(btn("放行"), "关口 0 放行"); } catch (e) {
          // 灰着时把后端清单未满足项带进缺口原因，免得下一轮再猜
          const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/gate0`);
          const g = r.ok() ? await r.json() : {};
          const unmet = (g.checks || []).filter((c) => !c.met).map((c) => `${c.label}：${c.detail}`).join("；");
          throw new Error(`${e.message}｜未满足：${unmet || "无（allowed_actions=" + JSON.stringify(g.allowed_actions) + " " + (g.blocked_reason || "") + "）"}`, { cause: e });
        }
      });
      await act("旧地址兼容跳转（p0-contract / p0-team / p0-kb）", async () => {
        for (const [old, to] of [["p0-contract", "p0-facts?view=contract"], ["p0-team", "settings?tab=team"], ["p0-kb", "p0-facts?view=kb"]]) {
          await page.goto(P(old));
          await expect(page, `${old} 没跳到 ${to}`).toHaveURL(new RegExp(`/project/${CODE}/${to.replace("?", "[?]")}`), { timeout: 10000 });
        }
      });
      await addLead2();
      await open(P("p0-facts", "?view=kb"));
    });

    // 交付件：手写大纲 → 逐章写正文 → 质量评审（模拟模型出“通过”）→ 提交签署 → 第二位项目经理逐章复核 → 签署 → 导出
    const deliverable = async (seg, d, name) => {
      const route = P(seg, `?d=${d}`);
      await open(route);
      const info = await deliv(d).catch(() => ({}));
      if (info.edit === "tool") {
        // issue 2075：工具类交付件（SOC 的 D2 调研包、D3 事实清单，products/soc.yaml edit: tool）由程序按依据生成、只读，
        // 页面没有“写大纲 / 写正文”（Deliverable.jsx docClass）；等程序生成，硬断言章节已落库，不静默通过
        await act(`${name} 程序生成`, async () => {
          if (d === "D2" && !(await chapters(d))) {
            // D2 在 D1 签署时生成（d2pack.on_d1_signed）；没生成出来时补填受访人、保存依据触发重新生成
            const basis = page.getByRole("region", { name: "生成依据" });
            if (await basis.count()) {
              for (const t of await basis.locator('input[placeholder="待填"]').all()) if (!(await t.inputValue())) await t.fill("虚拟受访人");
              await click(btn("保存依据", basis), "保存依据");
              await noAlert("保存依据");
            }
          }
          const why = async () => {
            if (d !== "D2") {
              // issue 2150：放行后排一次只生成 D3 的运行（agent_runs.chain=facts-only）；把运行状态带进缺口，没有运行即平台没发起（runs.facts_skip）
              const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/runs`);
              const list = r.ok() ? await r.json() : [];
              const runs = list.map((x) => `#${x.id} ${x.chain} ${x.status}${x.error ? `（${x.error.slice(0, 60)}）` : ""}`).join("；");
              return `D3 由回收完成关口放行后的事实清单运行生成｜运行：${runs || (r.ok() ? "无（平台没发起）" : `接口 ${r.status()}`)}`;
            }
            const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/survey/d2`);
            const s = r.ok() ? await r.json() : {};
            return `调研包状态：${s.status || r.status()}；待办：${(s.todo || []).join("；") || "无"}（“生成中”不动多为调研题库没导入：survey-import knowledge/question_bank/*.yaml）`;
          };
          try {
            await expect.poll(() => chapters(d), { timeout: 180000, intervals: [5000] }).toBeGreaterThan(0);
          } catch (e) {
            throw new Error(`${name} 程序没有生成章节（status=${(await deliv(d)).status}）｜${await why()}`, { cause: e });
          }
          await open(route);
        });
      } else {
        await act(`${name} 写大纲`, async () => {
          if (await chapters(d)) return;   // 已有章节（Agent 已起草）
          await click(btn("写大纲"), `${name} 写大纲`);   // issue 2075：按钮不在不再静默记通过
          // issue 2150：D5 有阻断规则 soc-sections（products/soc.yaml gates），大纲须含“设计目标”“目标运营模型”两章，否则评审硬阻断
          const outline = {
            D4: "一、范围与目标\n二、现状与差距\n三、整改建议\n四、监管要求对照",
            D5: "一、设计目标与原则\n二、目标运营模型\n三、方案取舍说明\n四、设计与主要差距的对应关系",
          }[d] || "一、范围与目标\n二、现状与差距\n三、整改建议";
          await page.getByLabel("章节标题").fill(outline);
          await click(btn("保存大纲"), "保存大纲");
          await noAlert("保存大纲");
          await expect.poll(() => chapters(d), { message: `${name} 保存大纲后章节没有落库`, timeout: 15000 }).toBeGreaterThan(0);
        });
      }
      await act(`${name} 写正文`, async () => {
        const toc = page.locator('section[aria-label="目录"] .toc button');
        // count() 不等待：大纲刚保存时目录可能还没渲染，先等到至少一章（第 8 轮三章全被静默跳过）
        await expect(toc.first(), `${name} 目录里没有章节`).toBeVisible({ timeout: 15000 });
        const n = await toc.count();
        for (let i = 0; i < n; i += 1) {
          const item = toc.nth(i);
          if (!(await item.getByText("无正文", { exact: true }).count())) continue;
          await item.click();
          await click(btn("写正文"), `第 ${i + 1} 章 写正文`);
          const ed = page.getByLabel("章节正文编辑");
          await ed.click();
          await ed.fill(`本章为虚拟项目演示正文（第 ${i + 1} 章）：按约定范围梳理现状与差距，提出整改建议。`);
          await click(btn("保存为新版本"), `第 ${i + 1} 章 保存为新版本`);
          await noAlert(`第 ${i + 1} 章保存`);
          await expect(item.getByText("无正文", { exact: true }), `第 ${i + 1} 章保存后仍无正文`).toHaveCount(0, { timeout: 15000 });
        }
        await expect(toc.getByText("无正文", { exact: true }), `${name} 写完后仍有章节无正文`).toHaveCount(0, { timeout: 15000 });
      });
      await act(`${name} 质量评审`, async () => {
        const s0 = await signoff(d);
        if (s0.status !== "drafting" || s0.gate) return;
        if ((s0.reasons || []).some((r) => /还没有完成的质量评审|重新评审/.test(r))) {
          await click(btn("重新核对").first(), "重新核对（发起质量评审）");
          await noAlert("发起质量评审");
        }
        const gateNow = async () => { const s = await signoff(d); return s.gate ? "通过" : (s.reasons || []).join("；"); };
        // issue 2075：评审跑完后，可驳回的阻断（评审 Agent 提的、知识⛔不能写的章 kb_blocked）由项目经理写理由驳回
        // ——产品给的路径（quality.waivable）；平台规则的硬阻断不能驳回，照实记缺口
        // 第 13 轮缺口 10/15：超时只报“没跑完”看不出根因，把最后一次签署前置的未满足原因带进缺口
        await expect.poll(gateNow, { timeout: 180000, intervals: [3000] }).toMatch(/^通过$|写理由驳回/).catch(async () => {
          throw new Error(`${name} 质量评审没有跑完｜未满足：${(await gateNow()).slice(0, 160) || "无原因（评审任务没回）"}`);
        });
        if (/写理由驳回/.test(await gateNow())) {
          await open(route);
          await click(btn("看阻断问题"), "看阻断问题");
          const list = page.getByRole("list", { name: "阻断问题" });
          await expect(list, "阻断问题清单没展开").toBeVisible({ timeout: 10000 });
          for (let i = 0; i < 20 && await btn("驳回", list).count(); i += 1) {
            await btn("驳回", list).first().click();
            await list.getByLabel("驳回理由").fill("虚拟演示项目：测试知识库未补齐本章依据，项目经理确认先交付并记入签署记录");
            await click(btn("确认驳回", list), "确认驳回");
            await noAlert("驳回阻断");
          }
        }
        // 第 3 轮（PR 1963）缺口 8：只报“门禁仍不通过”看不出卡在哪，把未满足原因带进缺口
        await expect.poll(gateNow, { timeout: 30000, intervals: [3000] }).toBe("通过").catch(async () => {
          throw new Error(`${name} 质量评审后门禁仍不通过｜未满足：${(await gateNow()).slice(0, 160) || "无原因"}`);
        });
        await open(route);
      });
      await act(`${name} 提交签署`, async () => {
        const s = await signoff(d);
        // D3 门禁 0 问题走核对并签署；有问题（merged_ready=false，如平台规则“重要”项）回到逐条核对走提交签署（r15 缺口）
        if (s.status !== "drafting" || (s.merged && s.merged_ready)) return;
        await click(btn("提交签署"), "提交签署");
        await noAlert("提交签署");
      });
      await act(`${name} 第二位项目经理复核`, async () => {
        const p2 = await lead2Page();
        const total = ((await signoff(d, p2)).reviewable || []).length;
        if (!total) return;
        await p2.goto(route);
        await p2.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
        const todo = p2.getByRole("region", { name: "现在要你做" });
        // 第 13 轮：按章号定位（不用 .first()），点开后等“复核通过”可用再点；点开后被刷新收起就重点，最多 3 次。
        // 上一章回包晚到收起下一章的竞争已在产品里修掉（issue 2075，Deliverable.jsx SectionReview onChanged 只收起本章）
        for (let left = total; left > 0; left -= 1) {
          const rows = (await signoff(d, p2)).reviewable || [];
          expect(rows.length, "待复核章数不对").toBe(left);
          const seq = rows[0].seq;
          const row = todo.getByRole("listitem").filter({ hasText: `复核第 ${seq} 章（` });
          const box = todo.locator(`[aria-label="复核第 ${seq} 章"]`);
          const pass = box.getByRole("button", { name: "复核通过", exact: true });
          let opened = false;
          for (let k = 0; k < 3 && !opened; k += 1) {
            await expect(row, `第 ${seq} 章待复核行没出来`).toHaveCount(1, { timeout: 15000 });
            if (!(await box.count())) await btn("看修订痕迹", row).click();
            opened = await expect(pass).toBeEnabled({ timeout: 10000 }).then(() => true, () => false);
          }
          expect(opened, `第 ${seq} 章 点“看修订痕迹”后复核区没展开或“复核通过”一直灰着`).toBe(true);
          await pass.click();
          await expect.poll(async () => ((await signoff(d, p2)).reviewable || []).length, { message: "复核后仍待复核", timeout: 15000 })
            .toBe(left - 1);
          await expect(row, `第 ${seq} 章复核后待复核行没消失`).toHaveCount(0, { timeout: 15000 });
        }
        await open(route);
      });
      await act(`${name} 签署`, async () => {
        const s = await signoff(d);
        if (s.status === "signed") return;
        const lr = s.latest_review;
        const why = `状态 ${s.status}；门禁 ${s.gate ? "通过" : (s.reasons || []).join("；") || "不通过"}${lr ? `；评审 阻断 ${lr.blocking} 重要 ${lr.major} 已驳回 ${lr.waived}` : "；无评审"}${s.sign_block ? `；${s.sign_block}` : ""}${s.expert_block ? `；${s.expert_block}` : ""}`;
        await click(btn(s.merged && s.merged_ready && s.status === "drafting" ? "核对并签署" : "签署"), `签署｜未满足：${why.slice(0, 200)}`);
        await okDialog();
        await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
        await noAlert("签署");
      });
      await act(`${name} 导出`, async () => {
        await click(btn("导出").first(), "导出");
        const dlg = page.getByRole("dialog", { name: /^导出：/ });
        // 第 13 轮：导出前自动检查有提示项时要先勾“已确认 N 项提示”，否则“导出”灰着
        const ack = dlg.getByRole("checkbox", { name: /^已确认 \d+ 项提示/ });
        await expect(dlg.getByRole("table", { name: "导出前自动检查" }), "导出前自动检查没出结果").toBeVisible({ timeout: 15000 }).catch(() => {});
        if (await ack.count()) await ack.check();
        const dl = page.waitForEvent("download", { timeout: 30000 });
        await click(btn("导出", dlg), "导出对话框·导出");
        await dl;
      });
    };
    // 客户确认记录（client_ack.CODES = D4、D5）：签署后登记，冻结点要它才放行下游（freeze.UPSTREAM：D4→D5，D5→D6、D7，D4/D5/D7→D8）
    // 第 3 轮（PR 1963）缺口 8～13：只给 D4 登记过，D6/D7 门禁报“上游 D5 还没有客户确认记录”
    const clientAck = (seg, d, title) => act(`${d} 登记客户确认`, async () => {
      await open(P(seg, `?d=${d}`));
      const more = page.getByText("更多资料");
      if (await more.count()) await more.first().click();
      const ack = page.getByRole("region", { name: "客户确认记录" });
      if (await ack.getByLabel("已登记的客户确认").count()) return;
      // 第 13 轮：确认人角色是下拉框（ClientAck.jsx，按角色不写姓名），不是输入框；选第一个角色
      await ack.getByLabel("确认人角色").selectOption({ index: 1 });
      await ack.getByLabel("确认日期").fill(TODAY);
      await ack.getByLabel("确认范围").fill("全文");
      // 假 PDF 后端打不开（client_docs._proof_text 用 pypdf），确认邮件改传 UTF-8 文本
      await ack.getByLabel("客户确认文件").setInputFiles({ name: `客户确认邮件-${d}-虚拟.txt`, mimeType: "text/plain", buffer: Buffer.from(`虚拟客户 BANK-A 安全负责人：已审阅${title}全文，确认。
`, "utf-8") });
      await click(btn("登记客户确认", ack), "登记客户确认");
      await expect(ack.getByLabel("已登记的客户确认").or(page.getByRole("alert")).first(), "登记客户确认后既没出记录也没报错").toBeVisible({ timeout: 15000 });
      await noAlert(`${d} 登记客户确认`);
    });
    // 会议页：开始会议 → 请您确认逐条“确认” → 回收“确认并刷新下游” → 关口放行（有关口的会）
    const meeting = async (seg, name, gate) => {
      await open(P(seg));
      let none = "";   // 产品口径“不需要开”（d4_midterm.open_return：发现表没有不符合 / 部分符合项）时后面三步不适用
      await act(`${name} 开始会议`, async () => {
        const start = btn("开始会议");
        if (!(await start.count())) return;
        await click(start.first(), "开始会议");
        // 第 13 轮缺口 7/13：开会被后端拒（中期汇报要发现表有不符合项、方案评审要 D5/D7 有大纲）时页面只出提示条，
        // 旧写法不判，下一步才报“没有请您确认列表”；这里等“开始会议”消失，否则把提示条原文带进缺口
        const tip = page.locator(".note-amber").first();
        await expect(start, "开始会议后仍停在会前").toHaveCount(0, { timeout: 15000 }).catch(async () => {
          const why = (await tip.count()) ? (await tip.innerText()).slice(0, 160) : "";
          // 第 3 轮（PR 1963）缺口 5～7：spec 手写 D4，发现表只由差距分析 Agent 同步（findings.sync_from_gap），没有不符合项时产品明确不需要中期汇报回流
          if (/不需要中期汇报回流/.test(why)) { none = why; return; }
          throw new Error(`${name} 开始会议失败｜${why || "无提示"}`);
        });
      });
      if (none) {
        rows.push({ step: `${name} 不适用`, ok: true, note: none });
        if (!gate) return;
      }
      // 第 11 轮：会期排在以后时会议页按日期停在“会前”段，“请您确认”列表不渲染，旧写法静默跳过 → 回收页“还有 26 项未点”。
      // 改为带 ?tab=live 进“会上”段，逐条点“确认”并等这一条保存后再点下一条，最后硬断言未点 0
      if (!none) await act(`${name} 请您确认逐条确认`, async () => {
        if (await page.getByRole("region", { name: /· 会议$/ }).first().getByText(/^已确认/).count()) return;
        await open(P(seg, "?tab=live"));
        const ask = page.getByRole("list", { name: "请您确认" });
        await expect(ask, `${name} 会议模式里没有“请您确认”列表`).toBeVisible({ timeout: 15000 });
        const rows = ask.locator("li[data-item]");
        // issue 2150 C：方案评审会开会时还没有评审意见（列表只有一行空提示），后端确认要求至少一条；先“记一条”无意见再逐条接受
        await expect(ask.locator("li").first(), `${name} “请您确认”列表没有加载出来`).toBeVisible({ timeout: 15000 });
        const opinion = page.locator('[aria-label="录入评审意见"]').first();
        if (!(await rows.count()) && (await opinion.count())) {
          const sel = opinion.getByLabel("涉及");
          const v = await sel.locator("option:not([value=''])").first().getAttribute("value", { timeout: 5000 }).catch(() => null);
          if (!v) throw new Error(`${name} 录入评审意见没有可选的交付件或章（D5～D7 尚无章节）`);
          await sel.selectOption(v);
          await opinion.getByLabel("评审意见").fill("无意见");
          await click(btn("记一条", opinion), `${name} 记一条`);
          await noAlert(`${name} 记一条`);
          await expect(rows.first(), `${name} 记一条后“请您确认”仍为空`).toBeVisible({ timeout: 15000 });
        }
        const n = await rows.count();
        // 每条第一个选项即“认可”（启动会“确认”、中期汇报“接受 / 没有”、方案评审“接受”，MeetingTabs.jsx CHOICES / MIDTERM / REVIEW），不弹框
        const first = (i) => rows.nth(i).locator("span.d-f > button").first();
        for (let i = 0; i < n; i += 1) {
          const b = first(i);
          if (!(await b.count()) || ((await b.getAttribute("class")) || "").split(" ").includes("on")) continue;
          const saved = page.waitForResponse((r) => r.request().method() !== "GET" && r.url().includes("/api/projects/"), { timeout: 15000 }).catch(() => null);
          await b.click();
          await saved;
          await expect(first(i), `${name} 第 ${i + 1} 条没保存上`).toHaveClass(/(^|\s)on(\s|$)/, { timeout: 10000 });
        }
        await noAlert(`${name} 请您确认`);
        await expect(page.locator('[aria-label="会上进度"]').first(), `${name} 逐条确认后仍有未点项`).toContainText("未点 0", { timeout: 10000 });
      });
      // issue 2075：会议页页签是“会议模式 / 纪要 / 回收 N / 意见”（MeetingTabs.jsx TABS）；已确认的会只显示“已确认”，不再有按钮
      if (!none) await act(`${name} 回收确认并刷新下游`, async () => {
        const tab = page.getByRole("tab", { name: /^回收/ });
        await expect(tab, `${name} 没有“回收”页签（会议没开始或还在会前）`).toHaveCount(1, { timeout: 10000 });
        await tab.click();
        const meetBox = page.getByRole("region", { name: /· 会议$/ }).first();
        if (await meetBox.getByText(/^已确认/).count()) return;
        const confirm = btn("确认并刷新下游");
        if (!(await confirm.count())) {
          const chip = await meetBox.locator(".u-chip").allInnerTexts();
          throw new Error(`确认并刷新下游 不在页面上｜页面显示：${chip.join("、").slice(0, 120)}`);
        }
        // 第 13 轮缺口 17：回收页预览（pv）没回来时按钮也灰着且不出“还有 N 项未点”提示，先等预览回来再判
        const note = page.locator(".note-amber").filter({ hasText: /^还有 \d+ 项未点/ });
        await expect(confirm.and(page.locator(":enabled")).or(note).first(), `${name} 回收预览没回来`).toBeVisible({ timeout: 20000 }).catch(() => {});
        if (await confirm.isDisabled()) {
          throw new Error(`确认并刷新下游 灰着｜${(await note.count()) ? (await note.first().innerText()).slice(0, 120) : "回收预览没回来（未点数未知）"}`);
        }
        await confirm.click();
        await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
        await noAlert("确认并刷新下游");
      });
      // 会后关口按钮文案是“通过关口 ①”等（MeetingGate.jsx okText），不是“放行”；走不通把后端未满足项带进原因
      if (gate) await act(`${name} 关口放行`, async () => {
        const box = page.locator('[aria-label="会后关口"]');
        if (await box.getByText("已放行", { exact: true }).count()) return;
        try { await click(box.getByRole("button", { name: /^通过关口/ }), `${name} 通过关口`); } catch (e) {
          const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/gates`);
          const g = ((r.ok() ? await r.json() : {}).gates || []).find((x) => x.meeting === seg) || {};
          const unmet = (g.checks || []).filter((c) => !c.met).map((c) => `${c.label}：${c.detail}`).join("；");
          throw new Error(`${e.message}｜未满足：${unmet || g.blocked_reason || "无"}`, { cause: e });
        }
        await noAlert(`${name} 关口放行`);
      });
    };

    // ── n1 启动会 ──
    await seg("2", "启动会：材料（D1）、会议", async () => {
      await open(P("n1-mat"));
      await deliverable("n1-mat", "D1", "D1 启动材料");
      // issue 2075：关口 ① 要“范围与计划确认单签回”（gates.py checks 1）：在启动材料页“登记签回”传签字页，未对位文件选“签回件 · 范围确认单”
      await act("启动会 登记范围确认单签回", async () => {
        await open(P("n1-mat"));
        await click(btn("登记签回"), "登记签回");
        const panel = page.locator('[aria-label="导入面板"]');
        // 第 11 轮：只有文件头的假 PDF 后端 pypdf 打不开（422“PDF 无法打开”），凭证没登记；签字页改传 PNG（图片不解析内容，页数按表单）
        const file = "范围确认单-虚拟.png";
        await panel.getByLabel("选择要导入的文件").setInputFiles({ name: file, mimeType: "image/png", buffer: png("scope") });
        // 第 10 轮：文件名含“范围确认单”时后端直接认出签回件（client_docs.SIGN_NAMES），不进“未对位”；两条路都接
        const type = panel.getByLabel(`${file} 的类型`);
        const form = panel.locator(`[aria-label="${file} 登记签字凭证"]`);
        const bad = panel.getByRole("alert");
        await expect(form.or(type).or(bad).first(), "签字页导入后既没认出签回件也没进“未对位”").toBeVisible({ timeout: 20000 });
        if (await bad.count()) throw new Error(`签字页导入报错：${(await bad.first().innerText()).slice(0, 120)}`);
        if (!(await form.count())) {
          await type.selectOption("signback");
          await panel.getByLabel(`${file} 的凭证类型`).selectOption("scope");
        }
        await form.getByLabel("签字日期").fill(TODAY);
        await form.getByLabel("页数").fill("1");
        await click(form.getByRole("button", { name: "登记签字凭证", exact: true }), "登记签字凭证");
        // 登记结果硬等：成功出“已登记签字凭证”，失败出 alert（带后端原因），不再静默
        const okNote = panel.getByRole("status").filter({ hasText: "已登记签字凭证" });
        await expect(okNote.or(bad).first(), "登记签字凭证后既没成功提示也没报错").toBeVisible({ timeout: 20000 });
        await noAlert("登记范围确认单签回");
        let scope = {};
        await expect.poll(async () => {
          const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/gates`);
          const g = ((r.ok() ? await r.json() : {}).gates || []).find((x) => x.id === "1") || {};
          scope = (g.checks || []).find((c) => c.key === "scope_signed") || {};
          return scope.met === true;
        }, { message: "登记后关口 ① 的“范围与计划确认单签回”仍未满足", timeout: 15000 }).toBe(true)
          .catch((e) => { throw new Error(`${e.message}｜${scope.detail || ""}`, { cause: e }); });
      });
      await meeting("n1-meet", "启动会", true);
    });
    // ── n2 现场访谈 ──
    await seg("3", "现场访谈：调研准备（D2）、现场调研回收关口", async () => {
      await open(P("n2-prep"));
      await deliverable("n2-prep", "D2", "D2 调研准备");
      // issue 2075：现场调研页签是“总览 / 场次 / 回收”（research.js ONSITE_TABS），回收完成关口在 ?tab=collect，默认页签是场次
      await open(P("n2-run", "?tab=collect"));
      // 第 13 轮：新项目没开调研场次、没发问卷，回收完成关口六条只差“资料收齐”（必需资料全是“未提供”）；
      // 按台账“逐项登记”把仍未回收的必需资料标“已收未传”（客户现场查阅、不上传），再放行（后端口径见 test_collect_gate_e2e_1962.py）
      // issue 2202（PR 2235）：项目没有任何纪要、已上传资料时，放行后事实清单运行停在“证据不足”卡上，D3 不生成；
      // 放行前在回收页签台账下“访谈纪要与现场观察”录一条虚拟现场观察（同 e2e-seed collect 段）
      await act("现场调研 录入一条虚拟现场观察", async () => {
        const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/evidences`);
        if (r.ok() && ((await r.json()) || []).some((e) => ["interview", "observation"].includes(e.kind) && e.status !== "deleted")) return;
        const box = page.getByRole("region", { name: "访谈纪要与现场观察" });
        await expect(box, "回收页签台账下没有“访谈纪要与现场观察”").toBeVisible({ timeout: 15000 });
        await click(btn("录入纪要 / 观察", box), "录入纪要 / 观察");
        await box.getByLabel("类别", { exact: true }).selectOption("observation");
        await box.getByLabel("标题", { exact: true }).fill("值班室巡查（虚拟）");
        await box.getByLabel("正文", { exact: true }).fill("值班台交接记录为纸质，夜间无人值守，告警由白班次日集中处理。");
        const saved = page.waitForResponse((x) => x.request().method() === "POST" && x.url().endsWith("/notes"), { timeout: 15000 });
        await click(btn("保存", box), "保存纪要");
        const res = await saved;
        if (!res.ok()) throw new Error(`录入现场观察 ${res.status()}：${(await res.text()).slice(0, 120)}`);
        await expect(box.getByText(/已保存，编号/), "录入现场观察后没有“已保存”").toBeVisible({ timeout: 15000 });
      });
      await act("现场调研 资料台账逐项登记（必需资料标已收未传）", async () => {
        const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/materials`);
        if (!r.ok()) throw new Error(`资料台账接口 ${r.status()}`);
        const todo = ((await r.json()).items || []).filter((i) => i.required && ["missing", "blocked"].includes(i.status));
        if (!todo.length) return;
        const box = page.getByRole("region", { name: "资料回流" });
        await click(btn("逐项登记", box), "逐项登记");
        for (const it of todo) {
          const row = box.locator("tr").filter({ has: page.getByLabel(`${it.code} 状态`, { exact: true }) });
          await row.getByLabel(`${it.code} 状态`, { exact: true }).selectOption("offline");
          await row.getByLabel(`${it.code} 说明`, { exact: true }).fill("客户现场提供查阅，未上传（虚拟）");
          const saved = page.waitForResponse((x) => x.request().method() === "PUT" && x.url().endsWith(`/materials/${encodeURIComponent(it.code)}`), { timeout: 15000 });
          await click(row.getByRole("button", { name: "保存状态", exact: true }), `${it.code} 保存状态`);
          const res = await saved;
          if (!res.ok()) throw new Error(`${it.code} 保存状态 ${res.status()}：${(await res.text()).slice(0, 120)}`);
        }
        await noAlert("资料台账逐项登记");
        let unmet = [];
        await expect.poll(async () => {
          const g = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/collect/summary`);
          unmet = ((g.ok() ? await g.json() : {}).gate?.conditions || []).filter((c) => !c.ok);
          return unmet.length;
        }, { message: "登记后回收完成关口仍有未满足项", timeout: 15000 }).toBe(0)
          .catch((e) => { throw new Error(`${e.message}｜${unmet.map((c) => `${c.label}：${c.missing.join("；")}`).join("｜").slice(0, 200)}`, { cause: e }); });
        await open(P("n2-run", "?tab=collect"));
      });
      await act("现场调研 回收完成关口放行", async () => {
        const box = page.getByRole("region", { name: "回收完成关口" });
        await expect(box, "回收页签里没有回收完成关口").toBeVisible({ timeout: 15000 });
        if (await box.getByText("已放行", { exact: true }).count()) return;
        try { await click(btn("放行（回收完成）", box), "放行（回收完成）"); } catch (e) {
          const why = box.locator('[aria-label="不能放行原因"]');
          throw new Error(`${e.message}｜${(await why.count()) ? (await why.innerText()).slice(0, 200) : ""}`, { cause: e });
        }
        await okDialog();
        await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
        await noAlert("回收完成关口放行");
      });
    });
    // ── n3 中期汇报 ──
    await seg("4", "中期汇报：事实（D3）、报告（D4 含客户确认）、材料、会议", async () => {
      await open(P("n3-facts"));
      await act("事实清单 逐条确认", async () => {
        const role = page.getByLabel("确认人角色");
        if (await role.count()) await role.first().fill("客户安全负责人（虚拟）");
        for (const b of (await btn("确认").all()).slice(0, 50)) if (await b.isEnabled()) await b.click();
      });
      await deliverable("n3-facts", "D3", "D3 事实清单");
      await open(P("n3-report"));
      await deliverable("n3-report", "D4", "D4 差距分析报告");
      await clientAck("n3-report", "D4", "差距分析报告");
      await open(P("n3-slides"));
      await meeting("n3-meet", "中期汇报会", true);
    });
    // ── n4 方案评审 ──
    await seg("4", "方案评审：方案与制度（D5～D7）、材料、会议", async () => {
      await open(P("n4-plan"));
      await deliverable("n4-plan", "D5", "D5 目标方案");
      await clientAck("n4-plan", "D5", "目标方案");
      for (const [d, name] of [["D6", "D6 制度包"], ["D7", "D7 路线图"]]) await deliverable("n4-plan", d, name);
      await open(P("n4-slides"));
      await meeting("n4-meet", "方案评审会", false);
    });
    const proof = async (kind, label) => act(`登记签字页·${label}`, async () => {
      const box = page.getByLabel("客户签字凭证");
      const sel = box.getByLabel("凭证类型");
      await expect(sel.locator(`option[value="${kind}"]`), `凭证类型没有“${label}”`).toHaveCount(1, { timeout: 5000 });
      await sel.selectOption(kind);
      await box.getByLabel("签字日期").fill(TODAY);
      await box.getByLabel("页数").fill("1");
      // 第 13 轮：假 PDF 被 pypdf 拒（422“PDF 无法打开”），凭证没登记 → 归档未完成 → 发起资料删除灰着；改传 PNG 并硬等登记结果
      await box.getByLabel("签字页文件").setInputFiles({ name: `${label}-虚拟.png`, mimeType: "image/png", buffer: png(kind) });
      await click(btn("登记签字页", box), "登记签字页");
      await expect(box.locator("li").filter({ hasText: `${label} · 已签` }).or(box.getByRole("alert")).first(), `登记${label}后既没出凭证也没报错`).toBeVisible({ timeout: 15000 });
      await noAlert(`登记${label}`);
    });
    // ── n5 结项汇报 ──
    await seg("4", "结项汇报：材料（D8）、会议", async () => {
      await open(P("n5-slides"));
      await deliverable("n5-slides", "D8", "D8 结项汇报");
      // PR 1963 r14 缺口 3：关口 ③ 只有“验收单签回”一项（gates.py checks 3，凭证 kind=acceptance），旧写法到归档页才登记 → 通过关口灰着；
      // 改为会前先在收尾 › 归档页登记验收单签字页，关口 ③ 放行时平台按签字日期登记验收日
      await open(P("n5-close", "?tab=archive"));
      await proof("acceptance", "验收单");
      await meeting("n5-meet", "结项汇报会", true);
    });
    // ── 交付管理 ──
    await seg("4", "交付管理四页签、交付设置", async () => {
      for (const seg of ["docs", "plan", "change", "exc", "settings"]) await open(P(seg));
    });

    // ── 收尾四步 ──
    await seg("4", "收尾 › 验收：登记验收日", async () => {
      await open(P("n5-close", "?tab=dispose"));
      await act("登记验收", async () => {
        // 关口 ③ 放行已按验收单签字日期登记验收日，按钮变“更正”，不再重登
        if (!(await btn("登记验收").count()) && await btn("更正").count()) return;
        await click(btn("登记验收"), "登记验收");
        await page.getByLabel("验收日").fill(TODAY);
        await click(btn("保存"), "保存验收日");
        await noAlert("登记验收");
      });
      await open(P("n5-close", "?tab=accept"));
    });
    await seg("4", "收尾 › 复盘：本项目无可沉淀", async () => {
      await open(P("n5-close", "?tab=retro"));
      await act("复盘无可沉淀", async () => {
        await click(btn("本项目无可沉淀"), "本项目无可沉淀");
        await page.getByLabel(/本项目无可沉淀的理由/).fill("虚拟演示项目，无可沉淀经验");
        await click(btn("确认无可沉淀"), "确认无可沉淀");
        await noAlert("复盘");
      });
    });
    await seg("4", "收尾 › 处置：确认处置清单、导出处置确认书", async () => {
      await open(P("n5-close", "?tab=dispose"));
      await act("确认处置清单", async () => {
        await click(btn("确认处置清单"), "确认处置清单");
        await page.getByLabel("项目代号", { exact: true }).first().fill(CODE);   // 同时只开一个代号确认框
        await page.getByLabel("确认声明", { exact: true }).first().check();
        await click(btn("确认").last(), "确认处置清单·确认");
        await noAlert("确认处置清单");
      });
    });
    await seg("4", "收尾 › 归档：生成归档包、登记验收单与处置确认书签字页", async () => {
      await open(P("n5-close", "?tab=archive"));
      await act("生成归档包", () => click(btn("生成归档包"), "生成归档包"));
      await proof("disposal", "数据处置确认书");   // 验收单签字页已在结项汇报会前登记（关口 ③）
    });
    await seg("4", "处置完成：项目经理发起资料删除 → 另一位业务负责人终确认", async () => {
      await open(P("n5-close", "?tab=dispose"));
      let started = false;
      await act("发起资料删除", async () => {
        let why = "";
        await expect.poll(async () => {
          const r = await page.request.get(`/api/projects/${encodeURIComponent(CODE)}/deletions/closing`);
          const s = r.ok() ? await r.json() : {};
          why = s.blocked_reason || `接口 ${r.status()}`;
          return s.ready === true || !!s.request;
        }, { message: "收尾顺序未就绪，不能发起资料删除", timeout: 15000 }).toBe(true)
          .catch((e) => { throw new Error(`${e.message}｜${why}`, { cause: e }); });
        await click(btn("发起资料删除"), "发起资料删除");
        await page.getByLabel("项目代号", { exact: true }).first().fill(CODE);
        await page.getByLabel("确认声明", { exact: true }).first().check();
        await click(btn("发起"), "发起");
        await noAlert("发起资料删除");
        started = true;
      });
      await act("终确认删除（第二位业务负责人）", async () => {
        if (!started) throw new Error("前一步未发起，跳过终确认");
        const p2 = await lead2Page();
        await p2.goto("/deletions");   // issue 2071：资料删除单独一页
        await p2.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
        const card = p2.getByRole("region", { name: /^删除申请 / }).filter({ hasText: CODE }).first();
        await card.getByRole("button", { name: "查看", exact: true }).click();
        // r14：选“已回流”须填投料编号，虚拟项目没有投料 → 选“无可回流内容”；客户不同意回流时下拉锁定，保持预置
        const flow = card.getByLabel(/经验回流情况/);
        if (await flow.isEnabled()) await flow.selectOption("none");
        await card.getByLabel("项目代号").fill(CODE);
        await card.getByLabel("确认声明").check();
        await card.getByRole("button", { name: "终确认删除", exact: true }).click();
        await p2.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
        // r14 缺口 4：删除完成后项目已不存在，n5-close 报“项目不存在”是正确口径（红线 6：不存在 / 非成员一律 404），改断言接口 404
        await expect.poll(async () => (await page.request.get(`/api/projects/${encodeURIComponent(CODE)}`)).status(),
          { message: "终确认删除后项目接口应返回 404（项目已删除）", timeout: 30000, intervals: [2000] }).toBe(404);
      });
    });
  } finally {
    mkdirSync(dirname(OUT), { recursive: true });
    writeFileSync(OUT, JSON.stringify({ generated_at: new Date().toISOString(), project: CODE, rows, gaps }, null, 2));
    console.log(`SOC 全链 ${CODE}：动作通过 ${rows.filter((r) => r.ok).length}，缺口 ${gaps.length} → ${OUT}`);
    for (const g of gaps) console.log(`  · ${g.step}｜${g.route || ""}｜${g.reason}`);
    await page.close();
    if (page2) await page2.close();
  }
});
