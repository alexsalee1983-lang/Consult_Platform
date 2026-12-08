// 六期 #920：顾问界面不显示交付链内部编号 D1～D8，也不显示节点编号，只写中文名（负责人 12-08 拍板 8）。
// 内部编号仍用于路由、接口和数据；导出文件名、审计、依据清单写“节点编号 + 中文名”，由后端 app/project/node_names.py 给。
export const DELIV_NAME = {
  D1: "启动包", D2: "调研包", D3: "调研事实清单", D4: "差距分析报告",
  D5: "目标方案", D6: "制度包", D7: "实施路线图", D8: "结项汇报",
};

// 有后端给的标题用标题，没有就用通用中文名；永远不退回内部编号。
export const delivName = (code, title) => (title && String(title).trim()) || DELIV_NAME[code] || "交付件";
