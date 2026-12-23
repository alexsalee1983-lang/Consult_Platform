"""六期 A218（#1511）：产品模板包（公司模板库 › 产品模板包；总成 v3.2 7.4、60-v7 公司模板页与版本与审批页）。

- 模板包放 products/packs/<产品代号>/：pack.yaml 写版本记录和文件清单，文件为 md 原文（随镜像 /srv/products）；
  SOC、IRE 于 2026-12-15 作为 v1 生效、带“待专家复核”（不挡使用，复核意见走新版候选，生效为 v1.1）。
- 只读：预览报告框架、问卷、访谈提纲等；改动走 公司模板 › 新版候选（app/project/doc_templates.py）。
- 新立项按产品套当前生效版，项目快照只记 {代号, 版本}，不存副本（app/project/configs.create）。
- 内容是公司模板，不含客户资料；不新增表、无迁移。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..core.yamlx import yaml_load
from . import config

PACKS_DIR = "packs"
ACTIVE = "active"
STATUS_NAMES = {ACTIVE: "已生效", "superseded": "已停用"}
KIND_NAMES = {"report": "报告", "questionnaire": "问卷", "interview": "访谈提纲", "sample": "示例报告"}


class PackError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _root() -> Path:
    return config.catalog_dir() / "products" / PACKS_DIR


def _load(d: Path) -> dict[str, Any] | None:
    f = d / "pack.yaml"
    if not f.is_file():
        return None
    data = yaml_load(f.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) and data.get("product") == d.name else None


def _raw() -> list[tuple[Path, dict[str, Any]]]:
    root = _root()
    if not root.is_dir():
        return []
    out = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        data = _load(d)
        if data:
            out.append((d, data))
    return out


def _active(data: dict[str, Any]) -> dict[str, Any] | None:
    return next((v for v in data.get("versions") or [] if v.get("status") == ACTIVE), None)


def _version_out(v: dict[str, Any]) -> dict[str, Any]:
    review = v.get("expert_review") == "pending"
    return {"version": str(v.get("version", "")), "label": str(v.get("label") or v.get("version", "")),
            "date": str(v.get("date", "")), "source": str(v.get("source", "")),
            "status": str(v.get("status", "")), "status_name": STATUS_NAMES.get(str(v.get("status")), str(v.get("status"))),
            "expert_review": "pending" if review else "done", "expert_pending": review,
            "note": str(v.get("note", ""))}


# #2043：产品模板包表“示例项目”列，只用虚拟客户代号；pack.yaml 写了 example_project 的以它为准
EXAMPLE_PROJECTS = {"SOC": "BANK-A", "IRE": "GRID-B", "DSM": "MFG-C"}
VIRTUAL_CODE = re.compile(r"(BANK|GRID|MFG)-[A-Z0-9]{1,4}")


def _example(data: dict[str, Any]) -> str:
    own = str(data.get("example_project") or "").strip().upper()
    return own if VIRTUAL_CODE.fullmatch(own) else EXAMPLE_PROJECTS.get(str(data["product"]), "BANK-A")


def _pack_out(data: dict[str, Any]) -> dict[str, Any]:
    cur = _active(data)
    return {"product": data["product"], "name": str(data.get("name", data["product"])), "example_project": _example(data),
            "current": _version_out(cur) if cur else None,
            "versions": [_version_out(v) for v in data.get("versions") or []],
            "files": [{"key": str(f["key"]), "title": str(f.get("title", "")), "level": str(f.get("level", "")),
                       "kind": str(f.get("kind", "")), "kind_name": KIND_NAMES.get(str(f.get("kind", "")), ""),
                       "source": str(f.get("source", "")), "purpose": str(f.get("purpose", ""))}   # #2040 样例来源、用途（可选）
                      for f in data.get("files") or []]}


def list_packs() -> list[dict[str, Any]]:
    return [_pack_out(data) for _, data in _raw()]


def get(product: str) -> dict[str, Any]:
    for _, data in _raw():
        if data["product"] == product:
            return _pack_out(data)
    raise PackError(404, "没有这个产品模板包")


def file_text(product: str, key: str) -> dict[str, Any]:
    """预览一个文件（md 原文）。只认 pack.yaml 里登记的文件名，不拼接请求里的路径。"""
    for d, data in _raw():
        if data["product"] != product:
            continue
        for f in data.get("files") or []:
            if str(f["key"]) == key:
                path = d / str(f["file"])
                if path.parent != d or not path.is_file():
                    raise PackError(404, "模板文件缺失，请联系知识管理员")
                pack = _pack_out(data)
                return {"product": product, "key": key, "title": str(f.get("title", "")),
                        "level": str(f.get("level", "")), "kind": str(f.get("kind", "")),
                        "version": pack["current"]["version"] if pack["current"] else "",
                        "text": path.read_text(encoding="utf-8")}
        break
    raise PackError(404, "没有这个模板文件")


def default_for(product: str) -> dict[str, str] | None:
    """新立项默认套用的模板包（当前生效版）；产品没有模板包时为 None。"""
    for _, data in _raw():
        if data["product"] == product:
            cur = _active(data)
            return {"product": product, "version": str(cur["version"])} if cur else None
    return None
