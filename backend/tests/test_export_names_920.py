"""六期 #920：导出文件名与导出清单写“节点编号 + 中文名”，不出现交付链内部编号 D1～D8。"""
from app.project.node_names import NODE, file_label


def test_node_numbers_follow_framework_table():
    # docs/项目交付整体框架.md 第十二节对照表
    assert NODE == {"D1": "③④", "D2": "⑥", "D3": "⑩", "D4": "⑫", "D5": "⑮", "D6": "⑯", "D7": "⑮", "D8": "⑱"}


def test_file_label_node_plus_title_and_safe():
    assert file_label("D4", "差距分析报告") == "⑫差距分析报告"
    assert file_label("D9", "附加材料") == "附加材料"           # 没有节点编号的只写中文名
    assert file_label("D6", "制度/流程:包") == "⑯制度_流程_包"  # 文件名不可用字符替换
    assert "D" not in file_label("D1", "")                      # 没有标题也不退回内部编号
