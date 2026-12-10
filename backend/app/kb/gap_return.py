"""六期 #1151 D29：来源与采集页“导入回传批次”（54-v4 知识链路 A 界面可见，原来只能命令行 kb-acquire-import）。

- upload：知识管理员上传采集机回传批次的 zip（平铺：manifest.json + 文件）。先在内存里检查是 zip、条目平铺、
  不超上限、带 manifest.json，否则整包拒收；原件只经 storage.py 存进知识区，耗时的核对入库走后台任务 kb.gap_return。
- _job：解压到临时目录，走 gap_pool.import_return（清单、哈希、白名单核对，通过才关缺口），再按命令行
  kb-acquire-import --auto-manifest 同口径生成下载清单走 autopublish，最后 check_intake 推入库报警、排法规生命周期复查。
审计只记大小、哈希前缀和任务号，不记文件名、网址（核对结果的审计 kb.gap.return 由 import_return 记）。
"""
from __future__ import annotations

import hashlib
import io
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.permissions import KNOWLEDGE_ADMIN, roles_of
from ..models import User
from ..services import jobs, storage
from . import acquisition as acq
from . import autopublish, gap_loop, gap_pool
from . import source_registry as reg

JOB_KIND = "kb.gap_return"
AREA = "knowledge"
MAX_BYTES = 200 * 1024 * 1024          # 上传的 zip
MAX_UNZIPPED = 500 * 1024 * 1024       # 解压后合计，防压缩炸弹
MAX_FILES = 500


def _check_zip(data: bytes) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise reg.SourceError(422, "不是 zip 文件") from None
    with z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        names = [i.filename for i in infos]
        if len(infos) > MAX_FILES + 1 or sum(i.file_size for i in infos) > MAX_UNZIPPED:
            raise reg.SourceError(413, "回传批次文件数或解压后大小超上限")
        if any("/" in n or "\\" in n or n in ("", ".", "..") for n in names):
            raise reg.SourceError(422, "回传批次要平铺（manifest.json 与文件同在 zip 根目录，不能有子目录）")
        if acq.RETURN_MANIFEST not in names:
            raise reg.SourceError(422, f"回传批次缺 {acq.RETURN_MANIFEST}")


def upload(db: Session, user: User, data: bytes) -> dict[str, Any]:
    if KNOWLEDGE_ADMIN not in roles_of(db, user.id):
        raise reg.SourceError(403, "只有知识管理员能导入回传批次")
    if not data or len(data) > MAX_BYTES:
        raise reg.SourceError(413, f"文件为空或超过 {MAX_BYTES // 1024 // 1024}MB")
    _check_zip(data)
    if not storage.enabled():
        raise reg.SourceError(503, "对象存储未启用，暂时不能导入")
    sha = hashlib.sha256(data).hexdigest()
    key = f"gap-return/{sha[:16]}.zip"
    storage.put(AREA, key, data)
    job_id = jobs.enqueue(db, JOB_KIND, {"key": key, "user": user.username}, created_by=user.username,
                          max_attempts=1)
    audit.record(db, actor=user.username, action="kb.gap.return_upload", result="allowed", size=len(data),
                 sha256=sha[:16], job_id=job_id)
    return {"job_id": job_id}


@jobs.handler(JOB_KIND)
def _job(payload: dict, ctx: jobs.JobContext | None) -> None:
    from ..core.db import SessionLocal

    actor = str(payload["user"])
    data = storage.get(AREA, str(payload["key"]))
    with SessionLocal() as db, tempfile.TemporaryDirectory() as tmp:
        user = db.scalar(select(User).where(User.username == actor))
        if user is None:
            raise RuntimeError("导入人已不存在")
        _check_zip(data)
        batch = Path(tmp) / "batch"
        batch.mkdir()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                if not info.is_dir():
                    (batch / info.filename).write_bytes(z.read(info))
        report, _closed = gap_pool.import_return(db, batch, actor=actor)
        if not report.ok:
            return                                  # 整批拒收，审计 kb.gap.return 已记问题类别
        text, _unmatched = gap_pool.publish_manifest(db, batch, skip=set(report.listing))
        stored: int | None = 0
        if len(text.splitlines()) > 1:
            manifest = Path(tmp) / "manifest.csv"
            manifest.write_text(text, encoding="utf-8")
            r = autopublish.run(db, user, manifest, batch)
            stored = sum(d.published + d.manual + d.unchanged for d in r.docs)
        gap_loop.check_intake(db, batch, report, stored, actor=actor)
        if stored:
            from . import basis_downgrade          # 六期 B59：回传入库当天再跑法规生命周期（与命令行一致）
            jobs.enqueue(db, basis_downgrade.SWEEP_KIND, {"day": date.today().isoformat()}, created_by=actor,
                         max_attempts=2)
