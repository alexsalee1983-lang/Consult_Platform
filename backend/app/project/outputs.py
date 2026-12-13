"""输出包与阶段包导出（四期 A33，docs/交付链输入输出方案.md 第六节、8.1）。

- 组件清单读产品配置 `outputs:`（C22 起草，规则见 tests/test_product_outputs.py），按交付件所在阶段分组给输出页；
  五期 A81：叠加生效的结构类定制项（项目经理确认后生效，沿用 customizations 结构类审批）——标题对上本交付件某组件名
  或编号的，“增加”纳入（可选组件 default: false 也出），“删除”不出；每个组件标 included 与定制项编号 customization。
  已签署的交付件标 signed，输出页给只读查看入口（非项目经理也可看、不可改）。
- 阶段包 = 该阶段每个交付件的单件导出（Word；组件里有 PPT 的另出 PPT）打成 zip，附“清单.txt”写导出了哪些、跳过哪些及原因。
  单件导出的规则全部沿用（未签署“草稿”水印、页脚导出编号、质量事件冻结、对外硬规则、严格保护占位符），每件照常记各自审计；
  阶段包另记一条 outputs.stage_export，只记阶段、件数、大小和摘要哈希，不记正文。
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import object_session

from ..agents.knowledge import product_code
from ..products import config as product_config
from .node_names import file_label

COMPONENT_KEYS = ("id", "name", "kind", "format", "gen", "to", "default", "client_signs", "truth", "per")


def _product(service: str) -> product_config.Product | None:
    try:
        return product_config.product(product_code(service))
    except product_config.CatalogError:
        return None


def _components(raw: list[Any] | None) -> list[dict[str, Any]]:
    out = []
    for c in raw or []:
        if isinstance(c, dict):
            out.append({k: c.get(k, False if k in ("client_signs", "truth") else None) for k in COMPONENT_KEYS})
    return out


def component_match(comps: list[dict[str, Any]], title: str) -> dict[str, Any] | None:
    """定制项章节标题对上的组件（按编号，或去空白后与组件名相等、包含完整组件名）。"""
    t = "".join((title or "").split())
    if len(t) < 2:
        return None
    for c in comps:
        name = "".join(str(c.get("name") or "").split())
        if t == c.get("id") or (len(name) >= 2 and (t == name or name in t)):
            return c
    return None


def deliverable_components(project: Any, dcode: str) -> list[dict[str, Any]]:
    prod = _product(project.service)
    return _components(((prod.raw.get("outputs") if prod else None) or {}).get(dcode))


def _overlay(project: Any, dcode: str, comps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """五期 A81：叠加本交付件生效的结构类定制项（增删组件）。"""
    from . import customizations                  # customizations 引用本模块，延迟导入
    db = object_session(project)
    items = customizations.effective(db, project, dcode) if db is not None and comps else []
    for c in comps:
        c["included"], c["customization"] = bool(c.get("default", True) is not False), ""
    for i in items:
        if i.kind != "structure" or i.action not in ("add", "remove") or i.deliverable_code != dcode:
            continue
        c = component_match(comps, i.section_title)
        if c is not None:
            c["included"], c["customization"] = i.action == "add", f"C-{i.id}"
    return comps


def packs(project: Any) -> dict[str, Any]:
    """输出页数据：阶段（按产品配置顺序）→ 交付件 → 组件（叠加结构类定制项）；外加结项复盘组件。"""
    prod = _product(project.service)
    outputs = (prod.raw.get("outputs") if prod else None) or {}
    stage_of = {d.code: d.stage for d in prod.deliverables} if prod else {}
    stages: dict[str, list[dict[str, Any]]] = {}
    for d in sorted(project.deliverables, key=lambda x: x.code):
        st = stage_of.get(d.code, "其他")
        stages.setdefault(st, []).append({
            "code": d.code, "title": d.title, "stage": st, "status": d.status, "signed": d.status == "signed",
            "revision": d.revision, "components": _overlay(project, d.code, _components(outputs.get(d.code)))})
    return {"stages": [{"stage": k, "deliverables": v} for k, v in stages.items()],
            "closeout": _components(outputs.get("closeout"))}


FORMAT_NAME = {"docx": "Word", "xlsx": "Excel", "pptx": "PPT"}
VIEW = {"docx": "doc", "pptx": "slides"}


def page(project: Any, dcode: str) -> dict[str, Any]:
    """交付件页（五期 A55）：改法与组件页签，都由产品配置定，不为每个 D 写一页。

    页签按 Word / Excel / PPT 排，平台内部组件（format: platform）不出页签；
    Excel 页签含发现表的看发现表（按行改优先级），其余表格只读、随导出下载。产品配置缺失时只给 Word 一个页签。
    """
    prod = _product(project.service)
    conf = prod.deliverable(dcode) if prod else None
    comps = _components(((prod.raw.get("outputs") if prod else None) or {}).get(dcode))
    tabs: dict[str, dict[str, Any]] = {}
    for c in comps:
        fmt = c["format"]
        if fmt not in FORMAT_NAME:
            continue
        tabs.setdefault(fmt, {"format": fmt, "components": []})["components"].append(c["name"])
    out = []
    for fmt, t in sorted(tabs.items(), key=lambda x: list(FORMAT_NAME).index(x[0])):
        view = VIEW.get(fmt) or ("findings" if "发现表" in t["components"] else "table")
        names = "、".join(t["components"])
        label = names if FORMAT_NAME[fmt] in names else f"{names} · {FORMAT_NAME[fmt]}"
        out.append({**t, "label": label, "view": view})
    if not any(t["view"] == "doc" for t in out):
        out.insert(0, {"format": "docx", "components": [], "label": "正文 · Word", "view": "doc"})
    return {"edit": conf.edit if conf else "doc", "tabs": out}


def stage_codes(project: Any, stage: str) -> list[str]:
    for st in packs(project)["stages"]:
        if st["stage"] == stage:
            return [d["code"] for d in st["deliverables"]]
    return []


def stage_zip(project: Any, stage: str, codes: list[str],
              export_one: Callable[[str, str], tuple[str, bytes] | str]) -> tuple[bytes, dict[str, Any]]:
    """export_one(交付件编号, 格式) → (文件名, 内容) 或跳过原因。返回 zip 与审计字段。"""
    p = packs(project)
    formats = {d["code"]: {c["format"] for c in d["components"] if c.get("included", True)}
               for st in p["stages"] for d in st["deliverables"]}
    titles = {d["code"]: d["title"] for st in p["stages"] for d in st["deliverables"]}
    buf = io.BytesIO()
    lines = [f"{project.code} · {stage} 阶段包", ""]
    exported = skipped = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for code in codes:
            for fmt in ["docx"] + (["pptx"] if "pptx" in formats.get(code, set()) else []):
                r = export_one(code, fmt)
                if isinstance(r, str):
                    skipped += 1
                    lines.append(f"跳过 {file_label(code, titles.get(code, ''))}（{fmt}）：{r}")
                else:
                    exported += 1
                    z.writestr(r[0], r[1])
                    lines.append(f"导出 {file_label(code, titles.get(code, ''))}（{fmt}）：{r[0]}")
        z.writestr("清单.txt", "\n".join(lines) + "\n")
    data = buf.getvalue()
    return data, {"stage": stage, "exported": exported, "skipped": skipped, "size": len(data),
                  "file_sha": hashlib.sha256(data).hexdigest()[:16]}
