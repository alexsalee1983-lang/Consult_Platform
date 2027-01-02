"""依据原文切条（二期 B7）：法规按条、标准只收条款目录、清单解析、切出的条目能导入，已被替代按已废止判。"""
import json
from datetime import date

from sqlalchemy import select

from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.kb import importer, sources
from app.kb.files import parse_entry
from app.models import KbItem, User

from .conftest import create_user

LAW = """中华人民共和国示范安全法
第一章 总则
第一条 为了保障示范安全，制定本法。
第二条 在境内建设、运营示范系统，适用本法。
依照第一条规定，本行为换行开头，
第一条 这一行在正文中换行开头，不是新的一条。
第二章 运行安全
第一节 一般规定
第三条 运营者应当按照等级保护制度的要求，
履行下列安全保护义务。
第三条之一 运营者应当制定应急预案。
第四条 本法自2030年1月1日起施行。
"""

STANDARD = """示范安全技术 基本要求
目次
8.1.4 安全计算环境 ........ 12
8.1 安全通用要求
8.1.4 安全计算环境
8.1.4.1 身份鉴别
应对登录的用户进行身份标识和鉴别，身份标识具有唯一性。
8.1.4.2 访问控制
应对登录的用户分配账户和权限。
"""

MANIFEST = """文件名,名称,发布机关,文号/标准号,发布日期,施行日期,现行状态,原网址,获取方式,替代文件
law.txt,中华人民共和国示范安全法,示范机关,主席令第1号,2029-06-01,2030-01-01,现行,https://example.gov.cn/1,已下载,
std.txt,示范安全技术 基本要求,示范标委,GB/T 99999-2029,2029-05-10,2029-12-01,已被替代,https://example.gov.cn/2,已下载,GB/T 99999-2031
old.txt,示范旧办法,示范机关,令第2号,2010-01-01,2010-03-01,已废止,,未公开,
"""


def test_cn_int():
    assert [sources.cn_int(x) for x in ("一", "十", "十二", "二十一", "一百零三", "两百", "7", "甲")] == \
        [1, 10, 12, 21, 103, 200, 7, 0]


def test_law_split_sequential_and_chapters():
    ps = sources.split_law([ln for ln in LAW.splitlines() if ln.strip()])
    assert [p.clause for p in ps] == ["第一条", "第二条", "第三条", "第三条之一", "第四条"]
    assert "不是新的一条" in ps[1].text                     # 正文换行开头的“第一条”不切
    assert ps[2].text == "运营者应当按照等级保护制度的要求，履行下列安全保护义务。"   # 断行拼回
    assert ps[2].context == "第二章 运行安全 第一节 一般规定"
    assert [p.key_part for p in ps] == ["1", "2", "3", "3-1", "4"]


def test_manifest_and_modes():
    docs, skipped = sources.read_manifest(MANIFEST.encode("utf-8-sig"))
    assert [d.file for d in docs] == ["law.txt", "std.txt"]
    assert "未公开" in skipped[0]
    law, std = docs
    assert (law.mode, law.status, law.effective, law.version) == ("law", "current", date(2030, 1, 1), "2029")
    assert (std.mode, std.status, std.version, std.replaced_by) == ("catalog", "superseded", "2029", "GB/T 99999-2031")



def test_manifest_bad_industry_skips_with_reason():
    """#498：清单适用行业写了平台不认的值（电信、医疗卫生），整份在读清单时跳过并说明，不再逐条退回。"""
    m = ("文件名,名称,文号/标准号,原网址,适用行业\n"
         "a.txt,甲办法,令第1号,https://www.gov.cn/a,电信\n"
         "b.txt,乙办法,令第2号,https://www.gov.cn/b,银行；保险\n")
    docs, skipped = sources.read_manifest(m.encode("utf-8"))
    assert [d.file for d in docs] == ["b.txt"]
    assert docs[0].industries == ["银行", "保险"]
    assert len(skipped) == 1 and "适用行业取值不对：电信" in skipped[0] and "a.txt" in skipped[0]

def test_catalog_has_no_body_text():
    docs, _ = sources.read_manifest(MANIFEST.encode())
    entries, rejected, note = sources.split_doc(docs[1], STANDARD.encode())
    assert not rejected and not note
    assert [e.title.split()[-2] for e in entries] == ["8.1", "8.1.4", "8.1.4.1", "8.1.4.2"]
    for e in entries:
        assert "身份标识具有唯一性" not in e.content.body and sources.CATALOG_NOTE in e.content.body
        assert (e.meta.layer, e.meta.doc_type, e.content.ref_code, e.content.ref_status) == \
            ("L4", "SRC", "GB/T 99999-2029", "superseded")


def test_guard_hit_rejected():
    d = sources.Doc(file="x.txt", title="示范办法")
    text = "第一条 正常条款。\n第二条 管理口令为 password=Abc!23456 。\n"
    entries, rejected, _ = sources.split_doc(d, text.encode())
    assert [e.content.title for e in entries] == ["示范办法 第一条"]
    assert len(rejected) == 1 and "机密级" in rejected[0][1] and "Abc" not in rejected[0][1]


def test_cli_split_then_import(tmp_path):
    src, out = tmp_path / "src", tmp_path / "out"
    src.mkdir()
    (src / "law.txt").write_text(LAW, encoding="utf-8")
    (src / "std.txt").write_text(STANDARD, encoding="utf-8")
    (tmp_path / "m.csv").write_text(MANIFEST, encoding="utf-8")
    assert cli_main(["kb-source-split", str(tmp_path / "m.csv"), "--dir", str(src), "--out", str(out)]) == 0
    files = sorted(p.name for p in out.glob("*.md"))
    assert len(files) == 9 and (out / "_report.json").is_file()
    e = parse_entry((out / files[0]).read_text(encoding="utf-8"))
    assert e.content.source_type == "public" and e.content.source_detail.startswith("公开资料：")

    name, *_ = create_user(("knowledge_expert",))
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        rs = importer.import_dir(db, u, out)
        assert [r.action for r in rs] == ["created"] * 9, [(r.file, r.message) for r in rs]
        art3 = db.scalar(select(KbItem).where(KbItem.import_key == sources.src_key("中华人民共和国示范安全法", "3")))
        v = art3.versions[-1]
        assert (v.ref_code, v.ref_status, v.effective_date) == ("主席令第1号", "current", date(2030, 1, 1))
        assert importer.import_dir(db, u, out)[0].action == "skipped"     # 草稿未处理


GUIDE = """示范事件分级指南
一、
特别重大示范事件
符合下列情形之一的，为特别重大示范事件：
1.示范系统大面积瘫痪。
二、
重大示范事件
（一）示范系统长时间中断。
四、这一行项号跳过三，不是新的一项。
三、对示范处理活动进行审计的，应当重点审查下列事项：
（一）是否取得示范同意。
注：本指南中的“以上”均包括本数。
"""


def test_item_split_sequential_and_headings():
    ps = sources.split_items([ln for ln in GUIDE.splitlines() if ln.strip()])
    assert [(p.clause, p.key_part, p.heading) for p in ps] == [
        ("一、", "1", "特别重大示范事件"), ("二、", "2", "重大示范事件"), ("三、", "3", "")]
    assert ps[0].text == "符合下列情形之一的，为特别重大示范事件：1.示范系统大面积瘫痪。"
    assert "不是新的一项" in ps[1].text                      # 跳号的“四、”留在正文里
    assert ps[2].text.startswith("对示范处理活动进行审计的") and ps[2].text.endswith("均包括本数。")


def test_item_mode_manifest_and_verify():
    m = ("文件名,名称,文号/标准号,原网址,切分方式\n"
         "g.txt,示范事件分级指南,示范办法附件,https://www.example.gov.cn/g,按项\n")
    (d,), _ = sources.read_manifest(m.encode())
    assert d.mode == "item"
    data = GUIDE.encode()
    entries, rejected, _ = sources.split_doc(d, data)
    assert [e.content.title for e in entries] == ["示范事件分级指南 一、 特别重大示范事件",
                                                  "示范事件分级指南 二、 重大示范事件", "示范事件分级指南 三、"]
    assert entries[0].key == sources.src_key("示范事件分级指南", "1")
    assert "continuous" in sources.verify(d, data, entries, rejected)     # 行首“四、”没切出来，转人工
    ok = GUIDE.replace("四、这一行项号跳过三，不是新的一项。\n", "").encode()
    e2, r2, _ = sources.split_doc(d, ok)
    assert "continuous" not in sources.verify(d, ok, e2, r2)


def test_law_stops_at_appendix_and_strips_pdf_page_numbers():
    d = sources.Doc(file="x.txt", title="示范等级保护管理办法")
    text = ("第一条 运营者应当开展定级、等— 5 —级测评。\n第二条 本办法自发布之日起施行。\n"
            "附件：示范定级审核表\n附件\n示范定级审核表\n第三条 表格里的说明，不是条款。\n")
    entries, rejected, _ = sources.split_doc(d, text.encode())
    assert [e.content.title for e in entries] == ["示范等级保护管理办法 第一条", "示范等级保护管理办法 第二条"]
    assert "审核表" not in entries[1].content.body
    assert sources.verify(d, text.encode(), entries, rejected) == ["official_source", "sha256", "code"]
    pdf = sources.parse.ParsedDoc(kind="pdf", sections=[sources.parse.Section(heading="", text=text)])
    assert sources._lines(pdf)[0] == "第一条 运营者应当开展定级、等级测评。"


FOREIGN_EN = """ARRANGEMENT OF SECTIONS
1. Objectives
2. Application
3. Exemption
1.—(1) The objectives of this Act are to safeguard the rights of data subjects.
(2) This subsection continues section one.
2.—(1) This Act shall apply to the processing of personal data.
4. A numbered line that skips three is not a new section.
3. This Act shall not apply to processing for household purposes.
SCHEDULE
Fees payable under the regulations.
"""

FOREIGN_FR = """Article Premier.
La présente loi a pour objet de protéger les données.
Article 2.
1) Toute collecte est soumise à la présente loi.
Article 3 : Les traitements temporaires sont exclus.
"""

FOREIGN_PT = """Artigo 1.º (Objecto)
A presente lei estabelece as regras.
Artigo 2.º
Âmbito de aplicação.
"""

FOREIGN_AR = """مادة (1)
مواد الإصدار.
مادة (2)
يعمل بهذا القانون.
المادة (١)
يقصد بالبيانات الشخصية أي بيانات تتعلق بشخص طبيعي محدد أو يمكن تحديده بشكل مباشر أو غير مباشر.
المادة (٢)
لا يجوز جمع البيانات الشخصية أو معالجتها إلا بموافقة صريحة من الشخص المعني بالبيانات.
المادة (٣)
يلتزم المتحكم بتعيين مسؤول لحماية البيانات الشخصية داخل الجهة.
"""


def _art(text: str) -> list[sources.Piece]:
    return sources.split_articles([ln for ln in text.splitlines() if ln.strip()])


def test_article_split_skips_contents_and_stops_at_schedule():
    ps = _art(FOREIGN_EN)
    assert [p.clause for p in ps] == ["Section 1", "Section 2", "Section 3"]
    assert "continues section one" in ps[0].text                  # 目录那一遍不取，正文逐条切
    assert "skips three" in ps[1].text                              # 跳号的“4.”不切
    assert "Fees" not in ps[2].text                                 # SCHEDULE 起为附件
    assert [p.key_part for p in ps] == ["1", "2", "3"]


def test_article_split_french_portuguese_arabic():
    assert [p.clause for p in _art(FOREIGN_FR)] == ["Article 1", "Article 2", "Article 3"]
    assert _art(FOREIGN_FR)[2].text == "Les traitements temporaires sont exclus."
    pt = _art(FOREIGN_PT)
    assert [p.clause for p in pt] == ["Artigo 1.º", "Artigo 2.º"] and pt[0].text.startswith("(Objecto)")
    ar = _art(FOREIGN_AR)                                           # 颁布条款 (1)(2) 之后正文重新从 1 起，取正文那一遍
    assert [p.clause for p in ar] == ["المادة 1", "المادة 2", "المادة 3"] and "بموافقة" in ar[1].text


FOREIGN_ASIA = """Pasal 1
Dalam Undang-Undang ini yang dimaksud dengan Data Pribadi adalah data tentang orang perseorangan.
Pasal 2
Undang-Undang ini berlaku untuk setiap Orang yang melakukan pemrosesan Data Pribadi.
"""

FOREIGN_VI = """Điều 1. Phạm vi điều chỉnh
Luật này quy định về dữ liệu cá nhân và bảo vệ dữ liệu cá nhân.
Điều 2. Giải thích từ ngữ
"""

FOREIGN_TH = """มาตรา ๑ พระราชบัญญัตินี้เรียกว่า พระราชบัญญัติคุ้มครองข้อมูลส่วนบุคคล
มาตรา ๒ พระราชบัญญัตินี้ให้ใช้บังคับตั้งแต่วันถัดจากวันประกาศในราชกิจจานุเบกษา
"""


def test_article_split_indonesian_vietnamese_thai():
    assert [p.clause for p in _art(FOREIGN_ASIA)] == ["Pasal 1", "Pasal 2"]
    vi = _art(FOREIGN_VI)
    assert [p.clause for p in vi] == ["Điều 1", "Điều 2"] and vi[0].text.startswith("Phạm vi")
    assert [p.clause for p in _art(FOREIGN_TH)] == ["มาตรา 1", "มาตรา 2"]


def test_law_split_traditional_chinese():
    lines = ["第一章 一般規定", "第一條 標的", "本法律訂定個人資料處理的一般制度。", "第二節 處理原則",
             "第二條 一般原則", "個人資料的處理應以透明的方式進行。"]
    ps = sources.split_law(lines)
    assert [p.clause for p in ps] == ["第一條", "第二條"]
    assert ps[1].context == "第一章 一般規定 第二節 處理原則" and "透明" in ps[1].text


def test_article_mode_manifest():
    m = ("文件名,名称,文号/标准号,原网址,切分方式\n"
         "a.txt,Demo Data Protection Act,Act No. 99 of 2030,https://www.example.gov.za/a,外文按条\n")
    (d,), _ = sources.read_manifest(m.encode())
    assert d.mode == "article"
    entries, rejected, _ = sources.split_doc(d, FOREIGN_EN.encode())
    assert [e.content.title for e in entries][0] == "Demo Data Protection Act Section 1" and not rejected


def test_article_split_suffix_and_repealed():
    """新加坡式：修正插入的“15A.”“26B.”接在 15、26 后面，“[Repealed …]”的条文照样切出，不中断。"""
    text = ("Short title\n1.  This Act is the Example Act.\n2.  In this Act, organisation means any person.\n"
            "2A.—(1)  This section applies to deemed consent.\n2B.  Notification required.\n"
            "3.  [Repealed by Act 40 of 2020]\n4.—(1)  An organisation must protect personal data.\n"
            "5.  See section 2A.\n")
    got = [(p.clause, p.key_part) for p in _art(text)]
    assert got == [("Section 1", "1"), ("Section 2", "2"), ("Section 2A", "2a"), ("Section 2B", "2b"),
                   ("Section 3", "3"), ("Section 4", "4"), ("Section 5", "5")]
    assert "Schedule paragraph" not in _art(text)[-1].text
    assert not sources._follows((3, "A"), (2, "B")) and not sources._follows((2, "A"), (2, "B"))


def test_article_split_hk_chinese_bare():
    """香港中文本：行首“1.簡稱及生效日期”“11A.豁免”，條號後直接接中文標題。"""
    text = "第1部\n導言\n1.簡稱及生效日期\n(1)本條例可引稱為某條例。\n2.釋義\n(1)在本條例中——\n2A.豁免\n本條不適用。\n3.《某條例》的過渡條文\n本條訂定過渡安排。\n"
    assert [p.clause for p in _art(text)] == ["Article 1", "Article 2", "Article 2A", "Article 3"]


def test_article_split_drops_part_headings():
    """PART 大标题是边界：新加坡一行“PART 6A NOTIFICATION …”、香港“Part 6A”+ 标题 +“(Part 6A added …)”都不进上一条正文。"""
    sg = ("1. Short title\nThis Act is the Demo Act.\n2. Interpretation\nIn this Act, demo means demo.\n"
          "PART 6A NOTIFICATION OF DATA BREACHES\n3. Notifiable breach\nA breach is notifiable.\n"
          "Part 7\nEnforcement of this Act\n4. Directions\nThe Commission may give directions.\n")
    ps = _art(sg)
    assert [p.clause for p in ps] == ["Article 1", "Article 2", "Article 3", "Article 4"]
    assert all("PART" not in p.text and "Part 7" not in p.text and "Enforcement" not in p.text for p in ps)
    hk = ("Part 1\nPreliminary\n1.Short title\nThis Ordinance is the Demo Ordinance.\n2.Interpretation\n"
          "In this Ordinance demo means demo.\nPart 6A\nUse of Personal Data in Direct Marketing\n"
          "(Part 6A added 18 of 2012 s. 21)\n3.Application\nThis Part applies to demo users.\n")
    ps = _art(hk)
    assert [p.clause for p in ps] == ["Article 1", "Article 2", "Article 3"]
    assert ps[1].text == "Interpretation In this Ordinance demo means demo." and "Part 6A" not in ps[2].text
    body = "1. Scope\nThis Act applies.\n2. Application\nPart 2 of this Act applies to demo users.\n"
    assert "Part 2 of this Act" in _art(body)[1].text


FRAMEWORK = """1. Introduction
This framework is a demo.
2. Demo Core
o GV.OC-01: The demo mission is understood
o GV.OC-02: Demo stakeholders are understood, and their needs and
expectations are considered
ID.IM-P1: Demo systems are inventoried
PO.1.1: Identify and document all demo requirements
GOVERN 1.1: Demo legal requirements are managed
GV.OC-01 The demo mission is (table reference without colon, not a heading)
3.1. Demo Profiles
A demo profile.
"""


def test_section_split_framework_ids_and_dotted_numbers():
    ps = sources.split_sections([ln for ln in FRAMEWORK.splitlines() if ln.strip()], with_text=True)
    assert [p.clause for p in ps] == ["1", "2", "GV.OC-01", "GV.OC-02", "ID.IM-P1", "PO.1.1", "GOVERN 1.1", "3.1"]
    by = {p.clause: p for p in ps}
    assert by["GV.OC-01"].text == "The demo mission is understood"        # 整句在标题行里：正文为空时取标题行
    assert "without colon" in by["GOVERN 1.1"].text  # 没有冒号的引用留在上一条正文
    assert by["GV.OC-02"].text == "expectations are considered"
    assert by["1"].heading == "Introduction" and by["3.1"].text == "A demo profile."


def _long_guide() -> str:
    """虚拟 NIST 式指南：目录页、超长章节（长段落 + 跨页表格行 + 页眉）、参考文献与附录（四期 A47）。"""
    para = " ".join(f"Demo sentence {i} explains how the demo team prepares for incidents." for i in range(400))
    rows = "\n".join(f"GV.RR-{i:02d} Demo role {i} | Demo owner | Demo note for row {i}" for i in range(1, 80))
    return ("Contents\n1. Introduction .......... 1\n2. Demo Preparation .......... 3\nReferences .......... 40\n"
            "Appendix A. Glossary .......... 42\n"
            "1. Introduction\nThis demo guide is virtual.\n"
            f"2. Demo Preparation\n{para}\nDemo Guide Page 7\n{rows}\nLAST-LINE-OF-SECTION-TWO is kept.\n"
            "References\n[1] Demo Reference One.\n"
            "Appendix A. Glossary\nDemo term: a virtual term.\n")


def test_section_long_clause_split_into_parts_not_truncated():
    d = sources.Doc(file="g.txt", title="Demo Guide", code="SP 800-DEMO", mode="section")
    entries, rejected, note = sources.split_doc(d, _long_guide().encode())
    assert not rejected and not note
    bodies = [e.content.body for e in entries]
    assert all(len(b) <= sources.MAX_CLAUSE_CHARS + 200 for b in bodies)
    sec2 = [e for e in entries if " 2 Demo Preparation" in e.content.title]
    assert len(sec2) >= 3                                      # 超长章节按句分成多条，不再截在 6000 字
    text = "".join(e.content.body for e in sec2)
    for i in (0, 399):
        assert f"Demo sentence {i} explains" in text
    assert "GV.RR-79 Demo role 79" in text and "LAST-LINE-OF-SECTION-TWO" in text
    assert sec2[0].key == sources.src_key("Demo Guide", "2")   # 第一部分 key 不变，引用校验照旧能找到
    assert len({e.key for e in sec2}) == len(sec2)
    assert "（续 2）" in sec2[1].content.title


def test_section_back_matter_not_merged_into_last_clause():
    d = sources.Doc(file="g.txt", title="Demo Guide", code="SP 800-DEMO", mode="section")
    entries, _, _ = sources.split_doc(d, _long_guide().encode())
    sec2 = "".join(e.content.body for e in entries if " 2 Demo Preparation" in e.content.title)
    assert "Demo Reference One" not in sec2 and "virtual term" not in sec2
    by = {e.content.title.removeprefix("Demo Guide SP 800-DEMO "): e for e in entries}
    assert "Demo Reference One" in by["References"].content.body
    assert "virtual term" in by["Appendix A Glossary"].content.body


LICENSED = """文件名,名称,发布机关,文号/标准号,发布日期,施行日期,现行状态,原网址,获取方式,版权授权
std.txt,示范安全技术 基本要求,示范标委,GB/T 99999-2029,2029-05-10,2029-12-01,现行,https://example.gov.cn/2,已下载,示范授权合同 2026-001
nolic.txt,示范安全技术 测评要求,示范标委,GB/T 99998-2029,2029-05-10,2029-12-01,现行,https://example.gov.cn/3,已下载,
sec.txt,示范安全技术 实施指南,示范标委,GB/T 99997-2029,2029-05-10,2029-12-01,现行,https://example.gov.cn/4,已下载,
"""


def test_licensed_standard_full_text():
    """B44：清单填了版权授权的标准不填切分方式也收正文，来源说明写授权依据。"""
    docs, skipped = sources.read_manifest(LICENSED.encode())
    std = docs[0]
    assert (std.file, std.mode, std.license) == ("std.txt", "section", "示范授权合同 2026-001")
    assert docs[1].mode == "catalog" and docs[1].license == ""
    entries, rejected, note = sources.split_doc(std, STANDARD.encode())
    assert not rejected and not note
    body = {e.title.split()[-2]: e.content.body for e in entries}
    assert "身份标识具有唯一性" in body["8.1.4.1"] and sources.CATALOG_NOTE not in body["8.1.4.1"]
    assert sources.LICENSED_NOTE in body["8.1.4.1"]
    assert all("示范授权合同 2026-001" in e.content.source_detail and "授权" in e.content.source_detail for e in entries)
    assert sources.verify(std, STANDARD.encode(), entries, rejected) == ["sha256", "timely"]   # 示范清单未写哈希、施行日期在后


def test_unlicensed_standard_cannot_take_full_text():
    """B44：没填版权授权的标准即使把切分方式写成 section 也不收正文，整份跳过并说明。"""
    m = LICENSED.replace("版权授权", "版权授权,切分方式").replace("2026-001", "2026-001,") \
        .replace("已下载,\nsec", "已下载,,\nsec").replace("4,已下载,", "4,已下载,,section")
    docs, skipped = sources.read_manifest(m.encode())
    assert [d.file for d in docs] == ["std.txt", "nolic.txt"]
    assert len(skipped) == 1 and "sec.txt" in skipped[0] and "版权授权" in skipped[0]


def test_international_standard_codes():
    """B44：国际标准与国内标准同等对待：没授权按条款目录，有授权收正文；NIST 不算标准仍按 section。"""
    m = ("文件名,名称,文号/标准号,原网址,版权授权\n"
         "a.txt,Information security management systems,ISO/IEC 27001:2022,https://www.iso.org/a,示范授权合同 2026-001\n"
         "b.pdf,Information security controls,ISO/IEC 27002:2022,https://www.iso.org/b,\n"
         "c.pdf,Cyber security for consumer IoT,ETSI EN 303 645 V2.1.1,https://www.etsi.org/c,\n"
         "d.pdf,Public-key and attribute certificate frameworks,ITU-T X.509 (10/2019),https://www.itu.int/d,\n"
         "e.pdf,Security and Privacy Controls,NIST SP 800-53 Rev. 5,https://csrc.nist.gov/e,\n")
    docs, skipped = sources.read_manifest(m.encode())
    assert not skipped
    assert [(d.mode, d.license) for d in docs] == [("section", "示范授权合同 2026-001"), ("catalog", ""),
                                                   ("catalog", ""), ("catalog", ""), ("section", "")]
    iso = docs[0]
    text = "Information security management systems\n4 Context of the organization\n4.1 Understanding the organization\n" \
           "The organization shall determine external and internal issues.\nA.5.1 Policies for information security\n" \
           "Information security policy shall be defined.\n"
    entries, rejected, _ = sources.split_doc(iso, text.encode())
    assert not rejected and any("shall determine external" in e.content.body for e in entries)
    assert any("A.5.1" in e.title and "policy shall be defined" in e.content.body for e in entries)


# #1120：文字识别件和方正文字层的标准条款号写法（全角、紧贴标题、点后有空格、编号与标题分行），虚构样例
OCR_STD = """前言
本文件为虚构样例。
８．１．５．２　审计管理
a) 应对审计管理员进行身份鉴别。
8.1.6.2制定和发布
a) 应指定专门的部门负责制度的制定。
8. 1. 10. 12 安全事件处置
a) 应及时报告发现的安全弱点。
６．１
关键业务识别
a) 应识别关键业务。
６．２
目录式标题……………… 12
9.2
12
3.5万元以下的罚款。
"""


def test_section_split_ocr_clause_number_variants():
    ps = sources.split_sections([ln for ln in OCR_STD.splitlines() if ln.strip()], with_text=True)
    by = {p.clause: p for p in ps}
    assert list(by) == ["8.1.5.2", "8.1.6.2", "8.1.10.12", "6.1"]
    assert by["8.1.5.2"].heading == "审计管理" and by["8.1.6.2"].heading == "制定和发布"
    assert by["8.1.10.12"].heading == "安全事件处置" and by["6.1"].heading == "关键业务识别"
    assert by["6.1"].text.startswith("a) 应识别关键业务")
    assert "６．２" in by["6.1"].text      # 目录行（带点线页码）不当标题，分行编号也不并


def test_ocr_clause_variants_link_controls():
    """切出的条目经 control_link 能挂上 MLPS 映射的控制项（diag855 的 8.1.5.2、8.1.6.2、8.1.10.12）。"""
    from app.kb import control_link

    d = sources.Doc(file="demo.pdf", title="虚构等级保护基本要求", code="GB/T 22239-2019", mode="catalog")
    ps = sources.split_sections([ln for ln in OCR_STD.splitlines() if ln.strip()], with_text=False)
    got = {}
    for p in ps:
        c = sources.to_entry(d, p).content
        got[p.clause] = control_link.suggest(c.title, c.body, ref_document=c.ref_document, ref_code=c.ref_code)
    assert "SOC.TEC.01" in got["8.1.5.2"] and "SOC.ORG.05" in got["8.1.6.2"]
    assert "SOC.PRC.02" in got["8.1.10.12"]


def test_std_no_leaves_english_lists_alone():
    assert sources._std_no("3. 5 demo items are required") == "3. 5 demo items are required"
    assert sources._std_no("８．１．５．２　审计管理") == "8.1.5.2 审计管理"
    assert sources._std_no("８．１") == "8.1"


SSO_EN = """Demo Cyber Act 2030
Short title
1.  This Act is the Demo Cyber Act 2030.
Interpretation
2.—(1)  In this Act, demo system means a computer under the control of BANK-A.
(2)  This section explains the demo system further.
Informal Consolidation – version in force from 1/1/2031
Demo Cyber Act 2030
2031 Ed.
3
PDF created date on: 01 Jan 2031
Singapore Statutes Online
© Demo Government 2031
Appointment of Commissioner
3.—(1)  The Minister must appoint a Commissioner of Demo Cybersecurity.
(2)  The Commissioner is responsible for the administration of this Act.
Informal Consolidation – version in force from 1/1/2031
Demo Cyber Act 2030
2031 Ed.
4
Duties of Commissioner
4.  The Commissioner must oversee demo systems
of the
Agency
and the
Demo Board.
Powers of Commissioner
5.  The Commissioner may issue codes of practice.
Informal Consolidation – version in force from 1/1/2031
Demo Cyber Act 2030
2031 Ed.
5
"""


def test_article_split_sso_heading_before_number():
    """#1617：新加坡 SSO 版式标题在条号前一行（“Appointment of Commissioner”换行后才是“3.—(1)”），标题归下一条，不落进上一条块尾。"""
    ps = _art(SSO_EN)
    assert [p.clause for p in ps] == ["Section 1", "Section 2", "Section 3", "Section 4", "Section 5"]
    assert [p.heading for p in ps] == ["Short title", "Interpretation", "Appointment of Commissioner",
                                       "Duties of Commissioner", "Powers of Commissioner"]
    assert all("Commissioner" not in p.text for p in ps[:2])
    assert ps[2].text.startswith("(1)  The Minister must appoint")
    assert "Agency" in ps[3].text                                   # 正文里折行的短行不当标题


def test_article_split_sso_footer_dropped():
    """#1617：SSO 页脚（Informal Consolidation、版次、页码、打印日期、网站名、版权、页眉法规名）不夹进条文。"""
    ps = _art(SSO_EN)
    for p in ps:
        for junk in ("Informal Consolidation", "2031 Ed.", "PDF created", "Singapore Statutes Online", "©",
                     "Demo Cyber Act 2030 2031"):
            assert junk not in p.text, (p.clause, junk)
    assert ps[1].text.endswith("explains the demo system further.")
    assert ps[0].text == "This Act is the Demo Cyber Act 2030."     # 正文里提到法规名照留


SSO_LONG_TITLE = """Short title
1.  This Act is the Demo Cyber Act 2030.
Duty to report demo incidents
1A.—(1)  The owner of a demo system must report each incident to the Commissioner.
(2)  The report must be made within 2 hours.
Current version as at 01 Jan 2031
Power to obtain information to ascertain if criteria for entity of special
demo cybersecurity interest fulfilled
1B.—(1)  The Commissioner may require BANK-A to provide information.
"""


def test_article_split_sso_wrapped_title_not_in_previous_clause():
    """#1694（15513）：折成两行的长标题与“Current version as at”页眉不串进上一条块尾。"""
    ps = _art(SSO_LONG_TITLE)
    by = {p.clause: p for p in ps}
    assert by["Article 1A"].text.endswith("within 2 hours.")
    assert by["Article 1B"].heading == ("Power to obtain information to ascertain if criteria for entity of special "
                                         "demo cybersecurity interest fulfilled")
    assert all("Current version" not in p.text for p in ps)


def _refs_guide() -> str:
    """虚拟 NIST 式参考文献段：条目折行、DOI 跨行、页眉页码夹在中间、编号“n.”像章节标题（#1694）。"""
    refs = []
    for i in range(1, 121):
        refs.append(f"[{i}] Demo Author {i} and Demo Coauthor. Demo paper title number {i} on virtual model attacks.\n"
                    f"In Proceedings of the Demo Conference, pages {i}-{i + 9}, 2030.\n"
                    + ("14. Demo Numbered Reference Looks Like A Heading\n" if i == 14 else "")
                    + f"https://doi.org/10.0000/demo.{i}")
        if i % 25 == 0:
            refs.append(f"NIST DEMO 100-2\nJanuary 2031\n{40 + i // 25}")
    return ("1. Introduction\nThis demo guide is virtual.\n"
            "References\n" + "\n".join(refs) + "\n"
            "Appendix A. Glossary\nDemo term: a virtual term.\n")


def test_section_references_split_by_entry():
    d = sources.Doc(file="g.txt", title="Demo Guide", code="SP 800-DEMO", mode="section")
    entries, rejected, _ = sources.split_doc(d, _refs_guide().encode())
    assert not rejected
    refs = [e for e in entries if "References" in e.content.title]
    assert len(refs) >= 2                                   # 超长参考文献段分成几条
    assert refs[0].key == sources.src_key("Demo Guide", "references")
    import re as _re
    seen: list[int] = []
    for e in refs:
        text = e.content.body.split("\n\n", 1)[1]
        assert text.startswith("[")                         # 每条从编号条目开头，不残留上条 DOI
        assert _re.search(r"https://doi\.org/10\.0000/demo\.\d+$", text)   # 结尾不截断
        assert "NIST DEMO 100-2" not in text and "January 2031" not in text   # 页眉不夹进来
        assert not _re.search(r"\n4\d\n|\s4\d\s*\n", text)
        seen += [int(n) for n in _re.findall(r"^\[(\d+)\]", text, _re.M)]
    assert seen == list(range(1, 121))                      # 不丢、不重、不跨条
    assert "Demo Numbered Reference" in "".join(e.content.body for e in refs)   # 参考文献段内“14.”不另起章节
    assert all("References" in e.content.title or "Demo Numbered" not in e.content.body for e in entries)
    assert any("Appendix A" in e.content.title and "virtual term" in e.content.body for e in entries)


def test_law_mode_falls_back_to_article_for_foreign_law():
    """#1832：清单“切分方式”留空默认 law，印尼 Pasal 原件切出 0 条；law 切不出时自动改按 article 切。"""
    d = sources.Doc(file="uu-pdp.txt", title="Undang-Undang Pelindungan Data Pribadi", code="UU 27/2022",
                    version="2022", url="https://jdih.komdigi.go.id/x", mode="law")
    entries, rejected, note = sources.split_doc(d, FOREIGN_ASIA.encode())
    assert len(entries) == 2 and not rejected
    assert "Data Pribadi" in entries[0].content.body
    assert "article" in note
    assert sources.verify(d, FOREIGN_ASIA.encode(), entries, rejected) == ["sha256"]   # 只差清单没写 sha256


# #2038：通知类公文（无“第X条”，以“一、（一）1.”分级）——虚拟样例，结构对应 #2025 抽检不通过的 4 条
NOTICE = """示范管理办公室关于开展示范网络安全检查工作的通知
各有关单位：
为加强示范系统安全管理，现就有关事项通知如下。
一、检查范围
（一）示范系统运营单位。
（二）示范平台运营单位，
包括其委托的运维单位。
二、检查内容
1.制度建设情况。
2.技术防护情况。
三、时间安排
2030年3月至5月。
四、有关事项
请各单位按时报送。
附件：1.示范检查表
2.示范报送模板
示范管理办公室
示范技术中心
2030年1月5日
附件1
示范检查表
一、管理制度
检查制度是否健全。
二、技术措施
检查防护措施是否到位。
附件2
示范报送模板
1.单位名称。
2.联系人。
政策性文件留言咨询
打印本页 关闭窗口
"""


def _notice_doc() -> sources.Doc:
    return sources.Doc(file="notice.txt", title="示范网络安全检查通知", code="示范办〔2030〕1号", version="2030",
                       url="https://example.gov.cn/n", mode="law")


def test_notice_split_by_cn_numbering_not_article():
    entries, rejected, note = sources.split_doc(_notice_doc(), NOTICE.encode())
    assert not rejected and "notice" in note
    heads = [e.content.body.split("\n", 1)[0] for e in entries]
    assert not any("Article" in h for h in heads)                     # 不再按境外 article 把“1.”当条号
    clauses = [h.removeprefix("## ").split(" ")[0] for h in heads]
    assert clauses == ["一、（一）", "一、（二）", "二、", "三、", "四、", "附件1", "附件1", "附件2"]
    texts = [e.content.body for e in entries]
    assert "示范平台运营单位，包括其委托的运维单位。" in texts[1]       # 断行拼回、小项不串
    assert "1.制度建设情况。2.技术防护情况。" in texts[2]               # “1.”留在本项正文
    assert "三、" not in texts[2] and "四、" not in texts[3]            # 不串入下一项（KB-013140）
    last = texts[4]
    assert last.endswith("请各单位按时报送。")                         # 落款、日期、附件清单不并入（KB-012865）
    for junk in ("附件：", "示范报送模板", "示范管理办公室", "示范技术中心", "2030年1月5日"):
        assert junk not in last
    assert "检查制度是否健全。" in texts[5] and "技术措施" in texts[6] and "管理制度" not in texts[6]
    assert "1.单位名称。2.联系人。" in texts[7] and "示范报送模板" in heads[7]   # 无项号附件整份一条、带标题（KB-013130）
    for t in texts:                                                    # 网页残留不进正文
        assert "打印本页" not in t and "关闭窗口" not in t and "留言咨询" not in t
    assert len({e.key for e in entries}) == len(entries)


def test_notice_item_without_heading_and_continuity():
    """项号行自带正文（“一、各单位应当……”）也切；核验能查出漏切的大项（KB-013131 起始缺项号）。"""
    text = "示范通知\n一、各单位应当建立制度。\n二、各单位应当定期检查。\n（一）每季度一次。\n（二）每年总结。\n三、本通知自印发之日起施行。\n二〇三〇年一月五日\n"
    d = _notice_doc()
    entries, rejected, _ = sources.split_doc(d, text.encode())
    heads = [e.content.body.split("\n", 1)[0].removeprefix("## ") for e in entries]
    assert heads == ["一、", "二、", "二、（一）", "二、（二）", "三、"]
    assert entries[1].content.body.endswith("各单位应当定期检查。")
    assert entries[-1].content.body.endswith("本通知自印发之日起施行。")
    assert "continuous" not in sources.verify(d, text.encode(), entries, rejected)
    assert "continuous" in sources.verify(d, text.encode(), entries[:1], rejected)   # 漏了“二、”


def test_web_residue_dropped_in_any_mode():
    """#2038：网页页脚残留（打印本页、关闭窗口、留言咨询、分享到等）整行去掉，法规按条时也不并进最后一条。"""
    text = LAW + "【打印本页】【关闭窗口】\n政策性文件留言咨询\n分享到：\n扫一扫在手机打开当前页\n"
    ps = sources.split_law(sources._drop_web_residue([ln for ln in text.splitlines() if ln.strip()]))
    assert ps[-1].text == "本法自2030年1月1日起施行。"
    keep = ["打印本页面的说明见第三条。"]          # 句子里提到的不删
    assert sources._drop_web_residue(keep) == keep


def test_notice_inline_date_and_unsigned_last_item_kept():
    """#2060：大项内单独成行的日期不当落款（其后大项不丢）；末项正文无句号不被当落款单位回删。"""
    text = ("示范通知\n一、检查范围\n检查期间如下：\n2030年3月1日\n请各单位配合。\n"
            "二、报送要求\n各单位须于月底前报送\n示范管理办公室\n2030年1月5日\n")
    d = _notice_doc()
    entries, rejected, _ = sources.split_doc(d, text.encode())
    texts = [e.content.body for e in entries]
    assert len(entries) == 2 and "请各单位配合" in texts[0] and "2030年3月1日" in texts[0]
    assert texts[1].endswith("各单位须于月底前报送")
    assert "示范管理办公室" not in texts[1] and "2030年1月5日" not in texts[1]
    assert "continuous" not in sources.verify(d, text.encode(), entries, rejected)


def test_notice_last_item_ending_with_org_suffix_without_stop_kept():
    """#2060：末项正文以“部/组”等单位后缀结尾且无句号，但前一行有落款单位时，只回删落款单位。"""
    text = ("示范通知\n一、检查范围\n检查范围覆盖各业务部\n"
            "二、报送要求\n报送对象为安全小组\n示范管理办公室\n2030年1月5日\n")
    d = _notice_doc()
    entries, _, _ = sources.split_doc(d, text.encode())
    texts = [e.content.body for e in entries]
    assert len(entries) == 2 and texts[0].endswith("各业务部")
    assert texts[1].endswith("安全小组") and "示范管理办公室" not in texts[1]


def test_notice_last_item_org_suffix_directly_before_date_kept():
    """#2060：末项唯一正文行以“组”结尾、无句号、后面直接接日期（无落款单位行），整行保留。"""
    text = ("示范通知\n一、检查范围\n检查范围覆盖各业务部\n"
            "二、报送要求\n报送对象为安全小组\n2030年1月5日\n")
    d = _notice_doc()
    entries, _, _ = sources.split_doc(d, text.encode())
    texts = [e.content.body for e in entries]
    assert len(entries) == 2 and texts[1].endswith("安全小组")


def test_notice_date_not_item_when_numbered_line_only_in_attachment():
    """#2097：落款日期后附件里有“二、”开头的行，不能让日期被当成正文。"""
    text = ("示范通知\n一、检查范围\n检查范围覆盖各业务部。\n示范管理办公室\n2030年1月5日\n"
            "附件1\n检查表\n一、基本情况\n二、检查结果\n")
    body, atts = sources._notice_parts([ln for ln in text.split("\n") if ln])
    assert body[-1] == "检查范围覆盖各业务部。" and "2030年1月5日" not in body
    assert len(atts) == 1


def test_notice_two_line_joint_signature_both_dropped():
    """#2097：联合发文两行落款单位都回删；末句正文不误删。"""
    text = ("示范通知\n一、检查范围\n检查范围覆盖各业务部。\n"
            "二、报送要求\n报送对象为安全小组\n示范管理办公室\n示范联合中心\n2030年1月5日\n")
    body, _ = sources._notice_parts([ln for ln in text.split("\n") if ln])
    assert body[-1] == "报送对象为安全小组"


def _law_doc() -> sources.Doc:
    return sources.Doc(file="law.txt", title="示范数据处理办法", code="示范令第1号", version="2030",
                       url="https://example.gov.cn/l", mode="law")


def test_split_law_cross_ref_line_not_split():
    """#2519 D1：行首“第三条规定的……”且上一行没有句末标点，是正文续行，不切条（SD-S2）。"""
    lines = ["第一条 处理者应当建立制度。", "第二条 处理者应当留存日志，", "第三条所称的情形、", "第四条至第五条所列事项除外。",
             "第三条 本办法自发布之日起施行。"]
    ps = sources.split_law(lines)
    assert [p.clause for p in ps] == ["第一条", "第二条", "第三条"]
    assert ps[1].text == "处理者应当留存日志，第三条所称的情形、第四条至第五条所列事项除外。"
    # 上一行以句末标点结束：仍按条号切（不放宽正常切条）
    ps = sources.split_law(["第一条 处理者应当建立制度。", "第二条的规定适用于全部处理者。"])
    assert [p.clause for p in ps] == ["第一条", "第二条"]


def test_verify_law_duplicate_article_line_fails_continuous():
    """#2519 D2：同一条号在行首出现两次（D1 续行除外）判 continuous 没过，转人工。"""
    d = _law_doc()
    ok = "第一条 处理者应当建立制度。\n第二条 处理者应当留存日志，\n第三条规定的情形除外。\n第三条 本办法自发布之日起施行。\n"
    entries, rejected, _ = sources.split_doc(d, ok.encode())
    assert len(entries) == 3
    assert "continuous" not in sources.verify(d, ok.encode(), entries, rejected)
    bad = "第一条 处理者应当建立制度。\n第二条 处理者应当留存日志。\n第三条规定的情形除外。\n第三条 本办法自发布之日起施行。\n"
    entries, rejected, _ = sources.split_doc(d, bad.encode())
    assert "continuous" in sources.verify(d, bad.encode(), entries, rejected)


def test_law_strips_trailing_org_and_date():
    """#2527 D5：law 方式最后一条后的落款机关、成文日期不并进最后一条（SD-S3），比照 notice。"""
    lines = ["第一条 处理者应当建立制度。", "第二条 本办法自发布之日起施行。", "示范市数据管理局", "示范市网信办",
             "2030年1月1日"]
    ps = sources.split_law(sources._body(lines))
    assert [p.text for p in ps] == ["处理者应当建立制度。", "本办法自发布之日起施行。"]
    # 没有成文日期行：不猜落款，原样保留
    ps = sources.split_law(sources._body(["第一条 处理者应当建立制度。", "第二条 下列单位适用本办法：", "示范市数据管理局"]))
    assert ps[-1].text == "下列单位适用本办法：示范市数据管理局"
    # 落款在附件之前也剥掉
    ps = sources.split_law(sources._body(["第一条 处理者应当建立制度。", "示范市数据管理局", "二〇三〇年一月一日",
                                          "附件：示范审核表", "一、审核项"]))
    assert ps[0].text == "处理者应当建立制度。"


def test_pdf_drops_cn_running_header_footer():
    """#2527 D6：中文 PDF 每页重复的页眉页脚行（同一行在多页页首页尾出现）去掉（SD-F3）。"""
    pages = [f"示范数据处理办法（试行）\n第{n}条 处理者应当履行第{n}项义务。\n示范市人民政府公报 第{i}页 共3页"
             for i, n in enumerate("一二三", 1)]
    pdf = sources.parse.ParsedDoc(kind="pdf", sections=[sources.parse.Section(heading=f"第 {i} 页", text=t)
                                                         for i, t in enumerate(pages, 1)])
    assert sources._lines(pdf) == ["第一条 处理者应当履行第一项义务。", "第二条 处理者应当履行第二项义务。",
                                   "第三条 处理者应当履行第三项义务。"]
    # 只在两页出现、或条文行在页首重复：不当页眉去掉
    two = sources.parse.ParsedDoc(kind="pdf", sections=[sources.parse.Section(heading="", text="页眉示例标题\n正文一。"),
                                                         sources.parse.Section(heading="", text="页眉示例标题\n正文二。")])
    assert sources._lines(two)[0] == "页眉示例标题"


def test_split_all_reports_truncated_count(tmp_path):
    """#2527 D4：条文末不是句末标点的条数记入 _report.json（只记数，不进 failed、不拦发布）（SD-T3）。"""
    src, out = tmp_path / "src", tmp_path / "out"
    src.mkdir()
    (src / "law.txt").write_text("第一条 处理者应当建立制度。\n第二条 处理者应当留存日志，\n第三条 本办法自发布之日起施行\n",
                                 encoding="utf-8")
    (tmp_path / "m.csv").write_text("文件名,名称,切分方式\nlaw.txt,示范截断办法,law\n", encoding="utf-8")
    r = sources.split_all(tmp_path / "m.csv", src, out)
    # #2629：第二条以逗号结尾（句中截断）并入下一段重切，不单独入库；合并后仍不以句末标点结尾的照旧只记数
    assert r.docs[0].entries == 2 and r.docs[0].truncated == 1
    assert "complete" not in r.docs[0].failed
    assert json.loads((out / "_report.json").read_text(encoding="utf-8"))["docs"][0]["truncated"] == 1
