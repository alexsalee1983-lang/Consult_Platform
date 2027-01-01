"""#2531（负责人 2027-01-01 选 A）：越南 116/2025 补采的两个政府法规公开域名登记进来源登记表即成官方主机。

平台没有写死的主机表：官方主机 = 来源登记表里正式来源的主机（#2186）。这里按资料仓种子清单的两行走
kb-source-seed（试用）→ kb-source-transition（另一位知识管理员转正式），核对：
- 转正式前两个主机都不算官方（已登记的 congbaocdn.chinhphu.vn、datafiles.chinhphu.vn 不覆盖兄弟子域名 vanban.）；
- 转正式后两个主机及其路径算官方，仿冒主机不算；采集机导出里有这两条。
"""
from sqlalchemy import select

from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT
from app.kb import source_registry, sources
from app.kb.gap_pool import whitelist
from app.models import KbSource

from .conftest import create_user

LIC = "外国政府官方公报或法律数据库公开文本，可内部引用并注明出处；转载全文前再核对站点条款"
SEED = ("name,url,publisher,license,authority_kind,note\n"
        f"越南司法部国家法律数据库,https://vbpl.moj.gov.vn/,越南司法部,{LIC},法律,#2531 越南 116/2025 补采\n"
        f"越南政府法规文件系统,https://vanban.chinhphu.vn/,越南政府办公厅,{LIC},法律,#2531 越南 116/2025 补采\n")
EXISTING = ("https://congbaocdn.chinhphu.vn/", "https://datafiles.chinhphu.vn/")
NEW = ("https://vbpl.moj.gov.vn/", "https://vanban.chinhphu.vn/")
DOCS = ("https://vbpl.moj.gov.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=1", "https://vanban.chinhphu.vn/?pageid=27160&docid=1")


def test_vn_sources_become_official_after_activation(tmp_path, capsys):
    expert, admin = create_user((KNOWLEDGE_EXPERT,))[0], create_user((KNOWLEDGE_ADMIN,))[0]
    path = tmp_path / "seed.csv"
    path.write_text(SEED, encoding="utf-8")
    assert cli_main(["kb-source-seed", str(path), "--as", expert, "--to", "trial"]) == 0
    with SessionLocal() as db:
        rows = {s.url: s for s in db.scalars(select(KbSource).where(KbSource.url.in_(NEW)))}
        assert set(rows) == set(NEW) and {s.status for s in rows.values()} == {"trial"}   # 不在白名单内，不自动转正式
        codes = [rows[u].code for u in NEW]
    with sources.official_whitelist(EXISTING):
        assert not any(sources.is_official(u) for u in DOCS)
    codes_file = tmp_path / "codes.txt"
    codes_file.write_text("\n".join(codes) + "\n", encoding="utf-8")
    assert cli_main(["kb-source-transition", "--codes-file", str(codes_file), "--to", "active", "--by", admin,
                     "--reason", "#2531 负责人 2027-01-01 同意"]) == 0
    capsys.readouterr()
    with SessionLocal() as db:
        wl = EXISTING + tuple(u for u in whitelist(db) if u in NEW)    # 缺口池白名单只读正式来源
        exported = {r["host"] for r in source_registry.export_for_collector(db)}
    assert {"vbpl.moj.gov.vn", "vanban.chinhphu.vn"} <= exported
    with sources.official_whitelist(wl):
        assert all(sources.is_official(u) for u in DOCS)
        assert not sources.is_official("https://vbpl.moj.gov.vn.evil.example/x")
        assert not sources.is_official("https://fakevanban.chinhphu.vn.example/x")
        assert not sources.is_official("https://moj.gov.vn/x")      # 只认登记的主机及其子域名，不放宽到上级域名

