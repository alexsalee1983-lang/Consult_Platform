// #1127 作业指导书验证清单 → 按角色 e2e 用例。编号与 docs/作业指导书/验证清单.md 一一对应；
// anchors 是清单“页面锚点 / 路由”列里应出现的片段（:code 写法），清单改了 src/sopChecklist.test.js 会报过时。
// 只验页面可达和关键文案，不改数据；本文件不引 @playwright/test，ctx 由 sop/suite.js 传入。
// 角色键：CONSULTANT 顾问（G）、PM 项目经理（P）、KB_ADMIN 知识管理员（K）；非成员检查用 OUTSIDER。

const side = (page) => page.locator("aside.side");

export const CASES = {
  CONSULTANT: [
    {
      id: "G1", title: "登录后左栏有 我的任务、我的项目、知识中心", anchors: ["/login"],
      // 首次登录强制改口令只在新账号上发生，测试账号已改过，此项不自动化
      async run({ page, expect }) {
        await page.goto("/");
        for (const t of ["我的任务", "我的项目", "知识中心"]) await expect(side(page)).toContainText(t);
      },
    },
    {
      id: "G2", title: "我的任务按项目过滤，去处理可跳转", anchors: ["/my-tasks"],
      async run({ page, expect, project, open, note }) {
        await open(`/my-tasks?project=${encodeURIComponent(project)}`);
        await expect(page.getByRole("heading", { level: 1, name: "我的任务" })).toBeVisible();
        await expect(page.getByRole("status", { name: "定位" })).toContainText(`只看 ${project}`);
        const go = page.locator("main a.btn", { hasText: "去处理" });
        if (!(await go.count())) return note(`${project} 当前没有“去处理”卡，跳转未验`);
        await go.first().click();
        await expect(page).not.toHaveURL(/\/my-tasks(\?|$)/);
        await expect(page.locator("main [role=alert]")).toHaveCount(0);
      },
    },
    {
      id: "G3", title: "项目卡进驾驶舱有工序条和下一个关口；非成员显示不存在", anchors: ["/projects", "/project/:code"],
      async run({ page, expect, project, open, as, note }) {
        await open("/projects");
        await page.locator(`a.pnl[href="/project/${project}"]`).click();
        await expect(page.getByRole("heading", { level: 1 })).toContainText("驾驶舱");
        await expect(page.getByRole("region", { name: "工序条" })).toBeVisible();
        await expect(page.getByRole("region", { name: "下一个关口" })).toBeVisible();
        const other = await as("OUTSIDER");
        if (!other) return note("未配置 TEST_ACCOUNT_OUTSIDER_*，非成员一半未验");
        const r = await other.request.get(`/api/projects/${encodeURIComponent(project)}`);
        expect(r.status(), "非成员取项目接口应 404").toBe(404);
        await other.goto(`/project/${encodeURIComponent(project)}`);
        await expect(other.getByLabel("项目不存在")).toBeVisible();
      },
    },
    {
      id: "G11", title: "交付件列表可达，有差距分析报告", anchors: ["/project/:code/deliverables"],
      async run({ page, expect, project, open }) {
        await open(`/project/${encodeURIComponent(project)}/deliverables`);
        await expect(page.locator("main")).toContainText("差距分析报告");
      },
    },
    {
      id: "G16", title: "投料箱可达，右上角有顾问对话入口", anchors: ["/kb/intake"],
      async run({ page, expect, open }) {
        await open("/kb/intake");
        await expect(page.getByRole("button", { name: "打开顾问对话" })).toBeVisible();
      },
    },
  ],
  PM: [
    {
      id: "P1", title: "驾驶舱预检可达", anchors: ["/project/:code"],
      async run({ page, expect, project, open }) {
        await open(`/project/${encodeURIComponent(project)}`);
        await expect(page.getByRole("region", { name: "项目进度" })).toBeVisible();
      },
    },
  ],
  KB_ADMIN: [
    {
      id: "K1", title: "左栏有知识中心和知识运营，无我的项目", anchors: ["/login"],
      async run({ page, expect }) {
        await page.goto("/");
        await expect(side(page)).toContainText("知识中心");
        await expect(side(page)).toContainText("知识运营");
        await expect(side(page)).not.toContainText("我的项目");
      },
    },
    {
      id: "K2", title: "我的任务切到全组，表头齐全", anchors: ["/my-tasks"],
      async run({ page, expect, open }) {
        await open("/my-tasks");
        await page.getByRole("tab", { name: "全组" }).click();
        const head = page.locator("main table thead").first();
        for (const t of ["类型", "事项", "派给", "已等", "超时"]) await expect(head).toContainText(t);
      },
    },
    {
      id: "K3", title: "投料箱可达，有“现在最缺”", anchors: ["/kb/intake"],
      async run({ page, expect, open }) {
        await open("/kb/intake");
        await expect(page.getByRole("region", { name: "现在最缺" })).toBeVisible();
      },
    },
    {
      id: "K8", title: "来源与采集可达", anchors: ["/kb/sources"],
      async run({ open }) { await open("/kb/sources"); },
    },
    {
      id: "K10", title: "知识缺口可达", anchors: ["/kb/gaps"],
      async run({ open }) { await open("/kb/gaps"); },
    },
    {
      id: "K11", title: "健康总览点不能写的格子跳到缺口页", anchors: ["/kb/health"],
      async run({ page, expect, open, note }) {
        await open("/kb/health");
        const cell = page.locator("button.hc.hc-w");
        if (!(await cell.count())) return note("热力图没有不能写的格子，跳转未验");
        await cell.first().click();
        await expect(page).toHaveURL(/\/kb\/gaps/);
      },
    },
    {
      id: "K12", title: "知识全景与运营指标可达", anchors: ["/kb/panorama", "/kb/ops/metrics"],
      async run({ page, expect, open }) {
        await open("/kb/panorama");
        await expect(page.getByRole("table", { name: "知识全景矩阵" })).toBeVisible();
        await open("/kb/ops/metrics");
        await expect(page.locator("main")).toContainText("抽检不通过率");
      },
    },
  ],
};

export const ALL_CASES = Object.values(CASES).flat();
