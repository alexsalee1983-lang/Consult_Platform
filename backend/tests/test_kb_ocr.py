"""四期 A50：扫描件与图片本地离线文字识别（Tesseract）。

引擎用替身（不依赖本机装没装 tesseract）测分流、置信度、核验、投料后台任务的检测与审计；
本机或 CI 装了 tesseract 时另跑一条真识别（Pillow 现画一张图）。
"""

import io
import json
import shutil

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import ocr, parse, sources
from app.main import app
from app.models import AuditLog, KbUpload
from app.services import jobs

from .conftest import create_user, logged_in_client, on_s3
from .kb_samples import blank_pdf_bytes, text_pdf_bytes

PNG_HEAD = bytes.fromhex("89504e470d0a1a0a")


@pytest.fixture()
def ocr_on(monkeypatch):
    monkeypatch.setenv("KB_OCR_ENABLED", "true")
    get_settings.cache_clear()
    parse._OCR_SEEN.clear()
    yield
    get_settings.cache_clear()
    parse._OCR_SEEN.clear()


@pytest.fixture()
def fake_engine(ocr_on, monkeypatch):
    """替身引擎：每页返回固定文字和置信度。"""
    state = {"text": "第一条 为了规范值班管理，制定本办法。", "conf": 91.0, "calls": 0}

    def page():
        state["calls"] += 1
        return ocr.OcrPage(text=state["text"], confidence=state["conf"], words=10)

    monkeypatch.setattr(ocr, "available", lambda pdf=False: True)
    monkeypatch.setattr(ocr, "pdf_bytes", lambda data, pages: [page() for _ in range(pages)])
    monkeypatch.setattr(ocr, "image_bytes", lambda data, suffix: page())
    return state


def _png(seed: int = 0) -> bytes:
    return PNG_HEAD + bytes([seed]) * 64


def test_parse_tsv_confidence_and_cjk_join():
    tsv = "\n".join([
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
        "5\t1\t1\t1\t1\t1\t0\t0\t1\t1\t90\t第一条",
        "5\t1\t1\t1\t1\t2\t0\t0\t1\t1\t80\t值班",
        "5\t1\t1\t1\t2\t1\t0\t0\t1\t1\t70\tArticle",
        "5\t1\t1\t1\t2\t2\t0\t0\t1\t1\t60\t1",
        "4\t1\t1\t1\t2\t0\t0\t0\t1\t1\t-1\t",
        "5\t1\t1\t1\t3\t1\t0\t0\t1\t1\t-1\t ",
    ])
    p = ocr.parse_tsv(tsv)
    assert p.text == "第一条值班\nArticle 1"
    assert p.words == 4 and p.confidence == 75.0


def test_scanned_pdf_still_rejected_when_disabled():
    with pytest.raises(parse.ParseError, match="扫描件"):
        parse.parse("scan.pdf", blank_pdf_bytes())


def test_engine_missing_falls_back_to_reject(ocr_on, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert not ocr.available(pdf=True)
    with pytest.raises(parse.ParseError, match="扫描件"):
        parse.parse("scan.pdf", blank_pdf_bytes())
    with pytest.raises(parse.ParseError, match="文字识别"):
        parse.parse("scan.png", _png())


def test_scanned_pdf_recognised_and_cached(fake_engine):
    data = blank_pdf_bytes(2)
    doc = parse.parse("scan.pdf", data)
    assert doc.kind == "pdf" and doc.ocr and doc.ocr_confidence == 91.0 and doc.pages == 2
    assert [s.heading for s in doc.sections] == ["第 1 页", "第 2 页"]
    assert doc.to_json()["ocr"] is True and doc.to_json()["ocr_confidence"] == 91.0
    assert parse.ocr_confidence(data) == 91.0
    parse.parse("scan.pdf", data)                       # 同一原件再解析不重识别
    assert fake_engine["calls"] == 2


def test_glyph_code_pdf_treated_as_scanned(fake_engine):
    """#871：文字层全是字形码（/G21/G25…）的 PDF 按扫描件走文字识别。"""
    data = text_pdf_bytes(["/G21/G25/G3A/G4F" * 20, "/G0A/G1B/G2C/G3D" * 20])
    doc = parse.parse("gbt.pdf", data)
    assert doc.ocr and fake_engine["calls"] == 2


def test_dot_leader_fullwidth_digits_and_placeholder_glyphs_not_readable():
    """#949：点线、全角数字与标点、方正替身字（U+7280–U+72FF）不算真文字；真汉字、拉丁字母算。"""
    junk = "…" * 200 + "６．１　７．２（）、。，" + "犌犅犜犻狉狋" * 30 + "/G43/G44/G4F" * 10 + "1.2.3 ...."
    assert parse.readable_chars(junk) == 0
    assert parse.readable_chars("网络安全等级保护 Scope 6.1") == 13


def test_toc_only_text_layer_treated_as_scanned(fake_engine):
    """#949：文字层只剩目录点线和条款号（GB/T 39204 那样）也按扫描件走文字识别。"""
    data = text_pdf_bytes(["6.1 ........................ 12 7.2 ........................ 15 /G43/G44" * 3,
                           "9.2 ........................ 20 11.3 ...................... 31" * 3])
    doc = parse.parse("gbt39204.pdf", data)
    assert doc.ocr and fake_engine["calls"] == 2


def test_text_pdf_with_few_glyph_codes_kept(fake_engine):
    data = text_pdf_bytes(["Section 1 Scope of this standard covers security controls /G21 here"])
    doc = parse.parse("ok.pdf", data)
    assert not doc.ocr and fake_engine["calls"] == 0


def test_allow_ocr_false_raises_needs_ocr(fake_engine):
    with pytest.raises(parse.NeedsOcr):
        parse.parse("scan.pdf", blank_pdf_bytes(), allow_ocr=False)
    with pytest.raises(parse.NeedsOcr):
        parse.parse("scan.jpg", bytes.fromhex("ffd8ff") + b"x" * 32, allow_ocr=False)
    assert fake_engine["calls"] == 0


def test_image_kind_by_content(fake_engine):
    doc = parse.parse("扫描.png", _png())
    assert doc.kind == "image" and doc.ocr
    with pytest.raises(parse.ParseError, match="不是 PNG 或 JPEG"):
        parse.parse("fake.png", b"GIF89a....")


def test_low_confidence_fails_verify_and_entry_marked(fake_engine, monkeypatch):
    monkeypatch.setenv("KB_OCR_MIN_CONFIDENCE", "95")
    get_settings.cache_clear()
    fake_engine["text"] = "第一条 为了规范值班管理，制定本办法。\n第二条 本办法适用于值班。"
    data = blank_pdf_bytes(1)
    d = sources.Doc(file="scan.pdf", title="值班管理办法", code="X-1", url="https://www.gov.cn/a.pdf")
    entries, rejected, _ = sources.split_doc(d, data)
    assert entries and "文字识别" in entries[0].content.source_detail
    assert "ocr_confidence" in sources.verify(d, data, entries, rejected)
    monkeypatch.setenv("KB_OCR_MIN_CONFIDENCE", "80")
    get_settings.cache_clear()
    assert "ocr_confidence" not in sources.verify(d, data, entries, rejected)


def test_evidence_text_only(fake_engine):
    from app.project import evidence

    with pytest.raises(parse.ParseError, match="项目资料不做文字识别"):
        evidence._parse_text_only("scan.pdf", blank_pdf_bytes())


@pytest.fixture()
def consultant():
    c = logged_in_client(app, create_user(("consultant",)))
    yield c
    c.__exit__(None, None, None)


def _run_parse_jobs():
    with SessionLocal() as db:
        while jobs.run_once(db, "test-worker", kinds=["kb.parse"]):
            pass


def _ocr_audit(upload_id: int) -> dict:
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "kb.ocr").order_by(AuditLog.id.desc())).all()
    for a in rows:
        d = json.loads(a.detail)
        if d.get("upload_id") == upload_id:
            return {"result": a.result, **d}
    raise AssertionError("没有 kb.ocr 审计")


@on_s3
def test_intake_scanned_ocr_in_background(consultant, fake_engine):
    r = consultant.post("/api/kb/intake", files={"file": ("扫描版.pdf", blank_pdf_bytes(4), "application/pdf")})
    assert r.status_code == 201, r.text
    assert fake_engine["calls"] == 0                    # 请求里不识别，放后台任务
    up = r.json()
    _run_parse_jobs()
    detail = consultant.get(f"/api/kb/intake/{up['id']}").json()
    assert detail["status"] == "parsed" and detail["section_count"] == 4
    a = _ocr_audit(up["id"])
    assert a["result"] == "allowed" and a["pages"] == 4 and a["ocr_confidence"] == 91.0
    assert "值班" not in json.dumps(a, ensure_ascii=False)          # 审计不记识别出的正文


@on_s3
def test_intake_ocr_text_hits_guard_deletes_original(consultant, fake_engine):
    fake_engine["text"] = "核心交换机 10.1.20.1 管理口令 Abc@12345"
    r = consultant.post("/api/kb/intake", files={"file": ("扫描件二.pdf", blank_pdf_bytes(3), "application/pdf")})
    assert r.status_code == 201, r.text
    _run_parse_jobs()
    with SessionLocal() as db:
        row = db.get(KbUpload, r.json()["id"])
        assert row.status == "failed" and "机密级" in row.error
    a = _ocr_audit(r.json()["id"])
    assert a["result"] == "blocked" and a["reason"] == "guard" and "Abc@12345" not in json.dumps(a)


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="本机没装 tesseract（CI 装了）")
def test_real_tesseract_on_drawn_image(ocr_on, monkeypatch):
    from PIL import Image, ImageDraw, ImageFont

    monkeypatch.setenv("KB_OCR_LANGS", "eng")
    get_settings.cache_clear()
    img = Image.new("RGB", (900, 200), "white")
    ImageDraw.Draw(img).text((30, 60), "Article 21 Duty Log", fill="black", font=ImageFont.load_default(size=48))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    doc = parse.parse("drawn.png", buf.getvalue())
    assert doc.ocr and "Duty" in doc.full_text() and doc.ocr_confidence and doc.ocr_confidence > 50


def _fake_tesseract(monkeypatch, conf_by_langs: dict[str, float]) -> list[str]:
    """替身 tesseract：按 -l 参数返回不同置信度，记下每次用的语种。"""
    calls: list[str] = []

    def run(args, timeout=ocr.PAGE_TIMEOUT, cwd=None):
        lang = args[args.index("-l") + 1]
        calls.append(lang)
        tsv = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        tsv += f"5\t1\t1\t1\t1\t1\t0\t0\t1\t1\t{conf_by_langs[lang]}\t{lang}\n"
        return type("R", (), {"stdout": tsv.encode()})()

    monkeypatch.setattr(ocr, "_run", run)
    return calls


def test_primary_langs_enough_no_rerun(ocr_on, monkeypatch, tmp_path):
    calls = _fake_tesseract(monkeypatch, {"chi_sim+eng": 88.0})
    page = ocr.image(tmp_path / "p.png")
    assert calls == ["chi_sim+eng"] and page.confidence == 88.0


def test_low_confidence_falls_back_to_full_langs(ocr_on, monkeypatch, tmp_path):
    full = ocr.DEFAULT_LANGS
    calls = _fake_tesseract(monkeypatch, {"chi_sim+eng": 40.0, full: 82.0})
    page = ocr.image(tmp_path / "p.png")
    assert calls == ["chi_sim+eng", full] and page.confidence == 82.0 and page.text == full


def test_fallback_keeps_better_primary_result(ocr_on, monkeypatch, tmp_path):
    full = ocr.DEFAULT_LANGS
    calls = _fake_tesseract(monkeypatch, {"chi_sim+eng": 50.0, full: 30.0})
    page = ocr.image(tmp_path / "p.png")
    assert len(calls) == 2 and page.confidence == 50.0


def test_primary_not_in_full_langs_single_pass(ocr_on, monkeypatch, tmp_path):
    monkeypatch.setenv("KB_OCR_LANGS", "eng")
    get_settings.cache_clear()
    calls = _fake_tesseract(monkeypatch, {"eng": 10.0})
    ocr.image(tmp_path / "p.png")
    assert calls == ["eng"]


def test_primary_empty_uses_full_langs(ocr_on, monkeypatch, tmp_path):
    monkeypatch.setenv("KB_OCR_PRIMARY_LANGS", "")
    get_settings.cache_clear()
    calls = _fake_tesseract(monkeypatch, {ocr.DEFAULT_LANGS: 10.0})
    ocr.image(tmp_path / "p.png")
    assert calls == [ocr.DEFAULT_LANGS]
