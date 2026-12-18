// issue 1528 第 7 条（A229；v7 “工作台数据：一个页签一份文件”）：5 个工作台的页签，按依赖顺序，一页签一份文件。
// 名称与顺序对照 design/screens/60-全平台规划设计演示-v7.html 的 WB（benches.test 逐项比对）；form 取工作台外壳四形态。
export const BENCHES = {
  kick: { title: "启动材料", tabs: [["confirm", "待确认事项", "table"], ["materials", "资料清单", "table"], ["confirm_sheet", "范围与计划确认单", "doc"], ["notice", "授权与告知书", "doc"], ["ppt", "启动会 PPT", "slides"], ["qa", "预判问答", "doc"]] },
  survey: { title: "调研准备", tabs: [["matrix", "信息源地图", "table"], ["survey", "问卷", "table"], ["outline", "访谈提纲", "doc"], ["observe", "观察清单", "table"], ["cal", "日程", "table"], ["send", "发放", "table"]] },
  mid: { title: "中期材料", tabs: [["facts", "事实清单", "table"], ["facts_confirm", "事实确认表", "table"], ["report", "差距报告", "doc"], ["ppt", "汇报 PPT", "slides"], ["qa", "预判问答", "doc"]] },
  plan: { title: "方案材料", tabs: [["tradeoff", "取舍决策卡", "doc"], ["target", "目标方案", "doc"], ["roadmap", "整改建议路线图", "table"], ["policy", "制度包", "doc"], ["ppt", "评审 PPT", "slides"], ["qa", "预判问答", "doc"]] },
  close: { title: "结项材料", tabs: [["ppt", "结项 PPT", "slides"], ["list", "交付件清单", "table"], ["accept", "验收单", "doc"], ["qa", "预判问答", "doc"]] },
};

// 给 Workbench 的页签：render(key) 把旧页面对应那一块搬进编辑区；没有 render 的页签显示“等前置”
export function benchTabs(bench, render = () => null, extra = {}) {
  return BENCHES[bench].tabs.map(([key, name, form]) => ({ key, name, form, render: () => render(key), ...(extra[key] || {}) }));
}
