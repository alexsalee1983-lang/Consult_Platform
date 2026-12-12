"""YAML 读取统一入口（#1092 走查：配置首次解析 4～5 s，全在纯 Python 解析）。

PyYAML 自带 libyaml 绑定时用 CSafeLoader（同为安全加载，快一个数量级），否则退回 SafeLoader；不加依赖。
"""
from typing import Any

import yaml

LOADER: type = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def yaml_load(text: str | bytes) -> Any:
    """等同 yaml.safe_load，只换更快的安全加载器。"""
    if LOADER is yaml.SafeLoader:
        return yaml.load(text, Loader=yaml.SafeLoader)
    return yaml.load(text, Loader=yaml.CSafeLoader)
