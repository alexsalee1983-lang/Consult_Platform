// #1127 作业指导书验证清单 → 按角色 e2e 用例。编号与 docs/作业指导书/作业指导书.md 附录 C 一一对应；
// anchors 是清单“页面锚点 / 路由”列里应出现的片段（:code 写法），清单改了 src/sopChecklist.test.js 会报过时。
// 只验页面可达和关键文案，不改数据；本文件不引 @playwright/test，ctx 由 sop/suite.js 传入。
// 角色键：CONSULTANT 顾问（G）、PM 项目经理（P）、KB_EXPERT 知识专家（E）、KB_ADMIN 知识管理员（K）、
// BIZ_OWNER 业务负责人（L）、SYSADMIN 系统管理员（S）、AUDITOR 安全审计员（AU）；非成员检查用 OUTSIDER。
// KB_ADMIN 账号须有 knowledge_admin 角色（知识运营 /system、/kb/ops/* 只对它可见，src/visibility.js），kb_expert 不行。

const side = (page) => page.locator("aside.side");
// 错误态：取数失败卡（Loading 的“加载失败”、LoadFail 的“没取到”）或带错误文案的 alert。
// 不能只数 [role=alert]：健康总览用 alert 渲染业务横幅（依据层可用率低于阈值等），不是页面出错（测试机 #1131 复核）。
export const ERROR_TEXT = /失败|错误|异常|超时|无法|出错|没取到|50[0234]/;
export const errorState = (page) => page.locator("main").locator("[role=alert], .pnl.err").filter({ hasText: ERROR_TEXT });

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
        // 我的任务页正常态没有 h1=「我的任务」：h1 是问候语（MyTasks.jsx:496 greeting()），PageHeader title="我的任务" 只在取数失败分支（:597）。
        await expect(page.getByRole("heading", { level: 1 })).toContainText(/早上好|下午好|晚上好|夜深了/);
        await expect(page.getByRole("status", { name: "定位" })).toContainText(`只看 ${project}`);
        const go = page.locator("main a.btn", { hasText: "去处理" });
        if (!(await go.count())) return note(`${project} 当前没有“去处理”卡，跳转未验`);
        await go.first().click();
        await expect(page).not.toHaveURL(/\/my-tasks(\?|$)/);
        await expect(errorState(page)).toHaveCount(0);
      },
    },
    {
      id: "G3", title: "项目卡进驾驶舱有工序树和当前节点；非成员显示不存在", anchors: ["/projects", "/project/:code"],
      async run({ page, expect, project, open, as, note }) {
        await open("/projects");
        await page.locator(`a.pjn[href="/project/${project}"]`).click();
        await expect(page.getByRole("heading", { level: 1 })).toContainText("驾驶舱");
        // 54-v4 驾驶舱（issue 1223）：工序灯在左栏工序树（nav 项目导航），关口在状态行；旧“工序条/下一个关口”区块已下线（#910 走测 G3）
        await expect(page.getByRole("navigation", { name: "项目导航" })).toBeVisible();
        // 首页（Overview）无“状态”行（状态行在分段驾驶舱页 CockpitDesk），按首页实有区块断言：② 当前节点、① 进度
        await expect(page.getByRole("region", { name: "当前节点" })).toBeVisible();
        await expect(page.getByRole("region", { name: "进度", exact: true })).toBeVisible();
        // #1724 判定（note-outsider.md）：OUTSIDER 账号 roles=[] 是「无角色」（403），不是「业务角色但非项目成员」（404，红线 6）。
        //   非成员 404 改用业务角色但非该项目的成员账号（CONSULTANT→CONSULTANT_NONMEMBER_PROJECT）验证；无角色账号仍验 403 文案。
        const other = await as("OUTSIDER");
        if (other) {
          const r = await other.request.get(`/api/projects/${encodeURIComponent(project)}`);
          expect(r.status(), "无角色账号取项目接口应 403").toBe(403);
          await other.goto(`/project/${encodeURIComponent(project)}`);
          await expect(other.getByText(/没有业务数据访问权限|没有权限执行此操作/)).toBeVisible();
        } else { note("未配置 TEST_ACCOUNT_OUTSIDER_*，无角色账号一半未验"); }
        const CONSULTANT_NONMEMBER = process.env.E2E_NONMEMBER_PROJECT || "GRID-B";
        if (CONSULTANT_NONMEMBER && CONSULTANT_NONMEMBER !== project) {
          const nm = await as("CONSULTANT");
          if (!nm) return note("未配置 TEST_ACCOUNT_CONSULTANT_*，业务角色非成员一半未验");
          const r2 = await nm.request.get(`/api/projects/${encodeURIComponent(CONSULTANT_NONMEMBER)}`);
          expect(r2.status(), "业务角色非成员取项目接口应 404").toBe(404);
          await nm.goto(`/project/${encodeURIComponent(CONSULTANT_NONMEMBER)}`);
          await expect(nm.getByLabel("项目不存在")).toBeVisible();
        } else { note("未配置 E2E_NONMEMBER_PROJECT，业务角色非成员一半未验"); }
      },
    },
    {
      id: "G9", title: "现场访谈 › 回收可达，三页签齐全", anchors: ["/project/:code/n2-back"],
      async run({ page, expect, project, open }) {
        await open(`/project/${encodeURIComponent(project)}/n2-back`);
        // #1595 起 n2-back 等旧段并入「现场调研」；回收页签在「回收与汇总」子页签（CollectSummary.jsx:12）
        await expect(page.getByRole("tablist", { name: "现场调研页签" })).toBeVisible();
        await expect(page.getByRole("tablist", { name: "回收与汇总页签" })).toBeVisible();
        for (const t of ["台账", "问卷汇总", "访谈汇总", "观察汇总", "追问清单"]) {
          await expect(page.getByRole("tab", { name: t })).toBeVisible();
        }
        await expect(page.getByRole("status", { name: "待上线" })).toHaveCount(0);
      },
    },
    {
      id: "G10", title: "中期汇报 › 报告可达，有判定例外页签", anchors: ["/project/:code/n3-report"],
      async run({ page, expect, project, open }) {
        await open(`/project/${encodeURIComponent(project)}/n3-report?tab=judge`);
        await expect(page.getByRole("status", { name: "待上线" })).toHaveCount(0);
        await expect(page.locator("main")).toContainText(/判定例外|本项目没有这份报告/);
      },
    },
    {
      // D4 名称随产品：SOC 型叫“现状评估报告”，ISO 型叫“差距分析报告”（docs/交付指导书-顾问.md 8.1）
      id: "G11", title: "交付件列表可达，有现状评估或差距分析报告", anchors: ["/project/:code/deliverables"],
      async run({ page, expect, project, open }) {
        await open(`/project/${encodeURIComponent(project)}/deliverables`);
        await expect(page.locator("main")).toContainText(/现状评估报告|差距分析报告/);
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
      id: "P1", title: "立项 › 预检可达（驾驶舱只留摘要）", anchors: ["/project/:code/p0-kb"],
      async run({ page, expect, project, open }) {
        await open(`/project/${encodeURIComponent(project)}/p0-kb`);
        await expect(page.getByRole("heading", { level: 1 })).toContainText("预检");
        await expect(page.getByRole("status", { name: "待上线" })).toHaveCount(0);
      },
    },
    {
      id: "P2", title: "立项 › 团队可达，链到团队与转交", anchors: ["/project/:code/p0-team"],
      async run({ page, expect, project, open }) {
        await open(`/project/${encodeURIComponent(project)}/p0-team`);
        await expect(page.getByRole("region", { name: "我方团队" })).toBeVisible();
        await page.getByRole("tablist", { name: "团队页签" }).getByRole("tab", { name: "客户接口人（通讯录）" }).click();
        await expect(page.getByRole("region", { name: "客户接口人" })).toBeVisible();
      },
    },
    {
      id: "P3", title: "立项 › 合同可达", anchors: ["/project/:code/p0-contract"],
      async run({ page, expect, project, open }) {
        await open(`/project/${encodeURIComponent(project)}/p0-contract`);
        // 54-v4：要点卡 ｜ 范围基线两页签互斥渲染，“范围怎么改”只在范围基线页签下
        await page.getByRole("tablist", { name: "合同页签" }).getByRole("tab", { name: "范围基线" }).click();
        await expect(page.getByRole("region", { name: "范围基线" })).toBeVisible();
        await expect(page.getByRole("region", { name: "范围怎么改" })).toBeVisible();
      },
    },
    {
      id: "P17", title: "中期汇报 / 方案评审 / 结项汇报会议页已上线（不是占位页）",
      anchors: ["/project/:code/n3-meet", "/project/:code/n4-meet", "/project/:code/n5-meet"],
      async run({ page, expect, project, open }) {
        for (const seg of ["n3-meet", "n4-meet", "n5-meet"]) {
          await open(`/project/${encodeURIComponent(project)}/${seg}`);
          await expect(page.locator("main")).not.toContainText("本页随六期后续工作项上线");
          await expect(page.locator("main").getByRole("button", { name: /开始会议|会议模式/ }).first()).toBeVisible();
        }
      },
    },
    {
      id: "P18", title: "中期汇报 / 方案评审 / 结项汇报材料页已上线（不是占位页）",
      anchors: ["/project/:code/n3-slides", "/project/:code/n4-slides", "/project/:code/n5-slides"],
      async run({ page, expect, project, open }) {
        for (const [seg, name] of [["n3-slides", "生成中期汇报 PPT"], ["n4-slides", "生成评审 PPT"], ["n5-slides", "导出结项汇报 PPT"]]) {
          await open(`/project/${encodeURIComponent(project)}/${seg}`);
          await expect(page.locator("main")).not.toContainText("本页随六期后续工作项上线");
          await expect(page.locator("main").getByRole("button", { name })).toBeVisible();
        }
      },
    },
  ],
  KB_EXPERT: [
    {
      id: "E1", title: "左栏无我的项目；我的专长页可达", anchors: ["/my-tasks", "/kb/card/practice?view=profile"],
      async run({ page, expect, open }) {
        await page.goto("/");
        await expect(side(page)).toContainText("知识中心");
        await expect(side(page)).not.toContainText("我的项目");
        await open("/kb/card/practice?view=profile");
      },
    },
    {
      id: "E2", title: "我的任务 我的 / 全组 可切换", anchors: ["/my-tasks"],
      async run({ page, expect, open }) {
        await open("/my-tasks");
        await expect(page.getByRole("tab", { name: "我的" })).toBeVisible();
        await page.getByRole("tab", { name: "全组" }).click();
        await expect(errorState(page)).toHaveCount(0);
      },
    },
    {
      id: "E10", title: "缺口与补齐可达", anchors: ["/kb/gaps"],
      async run({ open }) { await open("/kb/gaps"); },
    },
    {
      id: "E11", title: "健康总览“去我的任务”跳回我的任务", anchors: ["/kb/health"],
      async run({ page, expect, open, note }) {
        await open("/kb/health");
        const go = page.locator("main a", { hasText: "去我的任务" });
        if (!(await go.count())) return note("健康总览当前没有待认可的校准建议，跳转未验");
        await go.first().click();
        await expect(page).toHaveURL(/\/my-tasks/);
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
  BIZ_OWNER: [
    {
      id: "L1", title: "左栏有指标看板、质量事件；账户区有规则与阈值、保留期", anchors: ["/login"],
      async run({ page, expect }) {
        await page.goto("/");
        for (const t of ["指标看板", "质量事件"]) await expect(side(page)).toContainText(t);
        await page.locator("aside.side button.me").click();
        for (const t of ["规则与阈值", "保留期"]) await expect(page.getByRole("menuitem", { name: new RegExp(t) })).toBeVisible();
      },
    },
    {
      id: "L5", title: "我的任务可达", anchors: ["/my-tasks"],
      async run({ open }) { await open("/my-tasks"); },
    },
    {
      id: "L12", title: "质量事件可达", anchors: ["/quality-incidents"],
      async run({ open }) { await open("/quality-incidents"); },
    },
    {
      id: "L14", title: "指标看板可达", anchors: ["/indicators"],
      async run({ page, expect, open }) {
        await open("/indicators");
        await expect(page.getByRole("heading", { level: 1 })).toContainText("指标");
      },
    },
  ],
  SYSADMIN: [
    {
      id: "S1", title: "我的任务无业务卡；我的项目显示没有业务数据访问权限", anchors: ["/my-tasks"],   // /projects 写在清单“预期”列
      async run({ page, expect, open }) {
        await open("/my-tasks");
        await open("/projects");
        await expect(page.locator("main")).toContainText("没有业务数据访问权限");
      },
    },
    {
      id: "S4", title: "模型配置三卡显示状态，不显示密钥", anchors: ["/admin/models"],
      async run({ page, expect, open }) {
        await open("/admin/models");
        for (const t of ["大模型", "向量服务", "重排服务"]) await expect(page.getByRole("region", { name: t })).toBeVisible();
        // 密钥一行只写“已配置 / 未配置”
        const keys = page.locator("main tr", { hasText: "密钥" }).locator("td");
        for (const td of await keys.all()) await expect(td).toHaveText(/^(已配置|未配置)$/);
      },
    },
    {
      id: "S6", title: "运行状况：组件状况、网关排队、后台任务", anchors: ["/admin/status"],
      async run({ page, expect, open }) {
        await open("/admin/status");
        await expect(page.getByRole("table", { name: "组件状况" })).toBeVisible();
        for (const t of ["网关排队", "后台任务"]) await expect(page.getByRole("region", { name: t })).toBeVisible();
      },
    },
  ],
  AUDITOR: [
    {
      id: "AU1", title: "登录后首页是审计日志；我的任务显示这个角色看不到本页", anchors: ["/login"],
      async run({ page, expect, open }) {
        await page.goto("/");
        await expect(page).toHaveURL(/\/audit/);
        await open("/my-tasks");
        await expect(page.locator("main")).toContainText("这个角色看不到本页");
      },
    },
    {
      id: "AU2", title: "审计日志可达", anchors: ["/audit"],
      async run({ page, expect, open }) {
        await open("/audit");
        await expect(page.getByRole("heading", { level: 1 })).toContainText("审计日志");
      },
    },
    {
      id: "AU4", title: "审计日志有哈希链校验", anchors: ["/audit"],
      async run({ page, expect, open }) {
        await open("/audit");
        await expect(page.getByRole("region", { name: "哈希链校验" })).toBeVisible();
      },
    },
    {
      id: "AU5", title: "资料删除两页只读可达", anchors: ["/audit/deletions", "/audit/deletion-records"],
      async run({ page, expect, open }) {
        for (const r of ["/audit/deletions", "/audit/deletion-records"]) {
          await open(r);
          await expect(page.locator("main").getByRole("button", { name: /确认/ })).toHaveCount(0);
        }
      },
    },
  ],
};

export const ALL_CASES = Object.values(CASES).flat();
