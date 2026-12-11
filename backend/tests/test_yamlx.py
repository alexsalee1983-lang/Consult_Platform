"""#1092：配置 YAML 走 libyaml 安全加载器，结果与 safe_load 一致，仍拒绝任意对象构造。"""
from pathlib import Path

import pytest
import yaml

from app.core.yamlx import LOADER, yaml_load


def test_uses_libyaml_safe_loader_when_available():
    assert LOADER is (yaml.CSafeLoader if yaml.__with_libyaml__ else yaml.SafeLoader)


def test_same_result_as_safe_load_on_repo_configs():
    root = Path(__file__).resolve().parents[2]
    files = sorted((root / "backend/app").rglob("*.yaml"))[:40] + sorted((root / "products").rglob("*.yaml"))[:40]
    assert files
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert yaml_load(text) == yaml.safe_load(text), f


def test_still_refuses_python_objects():
    with pytest.raises(yaml.YAMLError):
        yaml_load("!!python/object/apply:os.system ['echo x']")


def test_safe_loader_fallback(monkeypatch):
    import app.core.yamlx as yx
    monkeypatch.setattr(yx, "LOADER", yaml.SafeLoader)
    assert yx.yaml_load("a: [1, 2]") == {"a": [1, 2]}
    with pytest.raises(yaml.YAMLError):
        yx.yaml_load("!!python/object/apply:os.system ['echo x']")


def test_no_module_calls_safe_load_directly():
    root = Path(__file__).resolve().parents[1] / "app"
    offenders = [str(p) for p in root.rglob("*.py")
                 if p.name != "yamlx.py" and "yaml.safe_load(" in p.read_text(encoding="utf-8")]
    assert offenders == []
