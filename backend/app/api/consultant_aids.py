"""顾问便利性（四期 A32）。要求业务角色；只有项目成员能用，非成员一律 404。

POST /api/projects/{code}/deliverables/{dcode}/word-return            回传改好的 Word（multipart：file），改过的章新建版本并发起评审
GET  /api/projects/{code}/confirmations/evidence?status=open|all       确认卡证据原文并排（页码、段落）与同源合卡
GET  /api/projects/{code}/cards?status=open|resolved|all               五期 A65 统一卡片（确认卡 + 事实确认，规则见 card_model.py）
GET  /api/projects/{code}/cards/spot-checks                            五期 A67 自动处理卡的抽检队列（card_cap.py）
POST /api/projects/{code}/cards/{id}/spot-check                        五期 A67 抽检结论（不通过退回人工）
GET  /api/projects/{code}/analysis-desk                                五期 A74 分析页专家判断台（六类判断、签 D3/D4 入口、历史）
POST /api/projects/{code}/analysis-desk/findings/{fid}                 五期 A74 对发现下判断：认可 / 例外说明 / 改口径（analysis_desk.py）
GET  /api/projects/{code}/gap-judgement?all=                          六期 A112 差距判定清单：默认只看“需你看”，附发现卡（gap_judgement.py）
POST /api/projects/{code}/gap-judgement/reasons                        #818 后台请依据与差距分析 Agent 补“需你看”理由（202）
POST /api/projects/{code}/gap-judgement/{fid}                          六期 A112 人点选判定或再补证
GET  /api/projects/{code}/tradeoffs                                    六期 A114 方案取舍：已知约束、取舍题、已定结果（tradeoffs.py）
POST /api/projects/{code}/tradeoffs/generate                           六期 A114 Agent 逐题给 2～3 个选项与利弊（后台任务）
GET  /api/projects/{code}/tradeoffs/{id}/preview?choice=               六期 A114 选某项对 D5 / D6 / D7 的影响预览（不落库）
POST /api/projects/{code}/tradeoffs/{id}                               六期 A114 人选并可写一句理由；A129 自定义、change 改选
POST /api/projects/{code}/tradeoffs/{id}/custom-assess                 issue 1273 自定义方案提交前 Agent 初评（可行性、人日、是否超范围）
POST /api/projects/{code}/tradeoffs/{id}/option                        六期 A244 决策卡选项五项行内改（卡未表决）
POST /api/projects/{code}/tradeoffs/{id}/recommend                     六期 A244 设为建议项 + 理由
POST /api/projects/{code}/tradeoffs/{id}/decider                       六期 A244 标须客户高层定 / 顾问可定（项目经理）
GET  /api/projects/{code}/post-interview                               六期 A110 访谈后补充：矛盾定案、口径敏感点、低置信确认、启动会待定项
POST /api/projects/{code}/post-interview/{qid}                         六期 A110 逐题选定（含再补证、改为…），结果进决定记录（post_interview.py）
GET  /api/projects/{code}/deliverables/{dcode}/sections/{seq}/kb-suggest?q=   编辑器知识侧栏：条款、公司做法、黄金样例

规则见 app/project/word_return.py、card_evidence.py、kb_suggest.py。
"""
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.auth import current_user
from ..core.db import get_db
from ..core.permissions import is_manager, project_for_member, require_business
from ..kb import search
from ..models import Confirmation, User
from ..project import ask_now
from ..project import (analysis_desk, card_cap, card_evidence, card_model, gap_judgement, kb_suggest, post_interview,
                       tradeoffs, word_return)
from ..project import deliverables as dsvc

router = APIRouter(prefix="/api/projects", tags=["consultant-aids"], dependencies=[Depends(require_business)])


def _load(db: Session, code: str, dcode: str, user: User):
    p = project_for_member(db, code, user)
    try:
        return p, dsvc.require_deliverable(db, p, dcode)
    except dsvc.DeliverableError as e:
        raise HTTPException(e.status, e.detail) from e


@router.post("/{code}/deliverables/{dcode}/word-return")
def word_return_upload(code: str, dcode: str, file: UploadFile | None = File(default=None),
                       db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)              # 先判成员（非成员 404），再看文件
    if file is None:
        raise HTTPException(422, "请选择改好的 Word 文件")
    data = file.file.read(word_return.MAX_BYTES + 1)
    try:
        r = word_return.apply(db, user, p, d, data)
    except word_return.WordReturnError as e:
        raise HTTPException(e.status, e.detail) from e
    return {"export_id": r.export_id, "changed": r.changed, "unchanged": r.unchanged, "missing": r.missing,
            "review": r.review, "review_note": r.review_note, "kept_refs": r.kept_refs}


@router.get("/{code}/confirmations/evidence")
def confirmation_evidence(code: str, status: str = Query(default="open", pattern="^(open|all)$"),
                          db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    q = select(Confirmation).where(Confirmation.project_id == p.id)
    if status == "open":
        q = q.where(Confirmation.status == "open")
    cards = list(db.scalars(q.order_by(Confirmation.id)))
    ev = card_evidence.evidence_for(db, p, cards)
    return {"groups": card_evidence.groups(cards, ev), "evidence": {str(k): v for k, v in ev.items()}}


@router.get("/{code}/cards")
def unified_cards(code: str, status: str = Query(default="open", pattern="^(open|resolved|all)$"),
                  db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[dict]:
    p = project_for_member(db, code, user)
    return card_model.list_cards(db, p, status)


@router.get("/{code}/analysis-desk")
def analysis_desk_view(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return analysis_desk.view(db, project_for_member(db, code, user))


class DeskIn(BaseModel):
    action: str
    reason: str | None = None
    priority: str | None = None
    fields: dict[str, str] | None = None
    keep: bool | None = None


@router.post("/{code}/analysis-desk/findings/{fid}", status_code=201)
def analysis_desk_act(code: str, fid: str, body: DeskIn, db: Session = Depends(get_db),
                      user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return analysis_desk.act(db, user, p, fid, body.action, body.model_dump(exclude_none=True))
    except analysis_desk.DeskError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/gap-judgement")
def gap_judgement_view(code: str, all: bool = Query(default=False), db: Session = Depends(get_db),
                       user: User = Depends(current_user)) -> dict:
    return gap_judgement.view(db, project_for_member(db, code, user), all)


@router.post("/{code}/gap-judgement/reasons", status_code=202)
def gap_judgement_reasons(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return {"job_id": gap_judgement.start_reasons(db, user, p)}
    except gap_judgement.GapJudgementError as e:
        raise HTTPException(e.status, e.detail) from e


class GapJudgeIn(BaseModel):
    action: str
    conclusion: str = ""


@router.post("/{code}/gap-judgement/{fid}", status_code=201)
def gap_judgement_act(code: str, fid: str, body: GapJudgeIn, db: Session = Depends(get_db),
                      user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return gap_judgement.act(db, user, p, fid, body.action, body.conclusion)
    except gap_judgement.GapJudgementError as e:
        raise HTTPException(e.status, e.detail) from e


@router.get("/{code}/tradeoffs")
def tradeoffs_view(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    return {**tradeoffs.view(db, p), "manager": is_manager(db, p, user)}   # A244：须谁定只项目经理切换


@router.post("/{code}/tradeoffs/generate", status_code=202)
def tradeoffs_generate(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return {"job_id": tradeoffs.start(db, user, project_for_member(db, code, user))}


@router.get("/{code}/tradeoffs/{cid}/preview")
def tradeoffs_preview(code: str, cid: int, choice: str = Query(default=""), db: Session = Depends(get_db),
                      user: User = Depends(current_user)) -> dict:
    try:
        return tradeoffs.preview(db, project_for_member(db, code, user), cid, choice)
    except tradeoffs.TradeoffError as e:
        raise HTTPException(e.status, e.detail) from e


class TradeoffIn(BaseModel):
    choice: str = ""                           # 空 + reason 即自定义方案（A129）
    reason: str = ""
    change: bool = False                       # A129 已定方向改选


@router.post("/{code}/tradeoffs/{cid}")
def tradeoffs_choose(code: str, cid: int, body: TradeoffIn, db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        c = tradeoffs.choose(db, user, p, cid, body.choice, body.reason, body.change)
    except tradeoffs.TradeoffError as e:
        raise HTTPException(e.status, e.detail) from e
    ask_now.on_card(db, user, c)               # 六期 B49：方案取舍作出选择后落补经验卡进“我的任务”（不阻塞）
    return tradeoffs.question_out(c)


class CustomAssessIn(BaseModel):
    text: str = ""


@router.post("/{code}/tradeoffs/{cid}/custom-assess")
def tradeoffs_custom_assess(code: str, cid: int, body: CustomAssessIn, db: Session = Depends(get_db),
                            user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return tradeoffs.assess_custom(db, user, p, cid, body.text)
    except tradeoffs.TradeoffError as e:
        raise HTTPException(e.status, e.detail) from e


class TradeoffOptionIn(BaseModel):
    key: str
    text: str | None = None
    cost: str | None = None
    period: str | None = None
    risk: str | None = None
    roadmap: str | None = None


@router.post("/{code}/tradeoffs/{cid}/option")
def tradeoffs_option(code: str, cid: int, body: TradeoffOptionIn, db: Session = Depends(get_db),
                     user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        c = tradeoffs.edit_option(db, user, p, cid, body.key, body.model_dump(exclude={"key"}))
    except tradeoffs.TradeoffError as e:
        raise HTTPException(e.status, e.detail) from e
    return tradeoffs.question_out(c)


class TradeoffRecommendIn(BaseModel):
    key: str
    reason: str = ""


@router.post("/{code}/tradeoffs/{cid}/recommend")
def tradeoffs_recommend(code: str, cid: int, body: TradeoffRecommendIn, db: Session = Depends(get_db),
                        user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        c = tradeoffs.recommend(db, user, p, cid, body.key, body.reason)
    except tradeoffs.TradeoffError as e:
        raise HTTPException(e.status, e.detail) from e
    return tradeoffs.question_out(c)


class TradeoffDeciderIn(BaseModel):
    decider: str


@router.post("/{code}/tradeoffs/{cid}/decider")
def tradeoffs_decider(code: str, cid: int, body: TradeoffDeciderIn, db: Session = Depends(get_db),
                      user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        c = tradeoffs.set_decider(db, user, p, cid, body.decider)
    except tradeoffs.TradeoffError as e:
        raise HTTPException(e.status, e.detail) from e
    return tradeoffs.question_out(c)


@router.get("/{code}/post-interview")
def post_interview_view(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    return post_interview.view(db, project_for_member(db, code, user))


class PostInterviewIn(BaseModel):
    choice: str
    value: str = ""


@router.post("/{code}/post-interview/{qid}", status_code=201)
def post_interview_answer(code: str, qid: str, body: PostInterviewIn, db: Session = Depends(get_db),
                          user: User = Depends(current_user)) -> dict:
    p = project_for_member(db, code, user)
    try:
        return post_interview.answer(db, user, p, qid, body.choice, body.value)
    except post_interview.PostInterviewError as e:
        raise HTTPException(e.status, e.detail) from e


class SpotIn(BaseModel):
    passed: bool


@router.get("/{code}/cards/spot-checks")
def card_spot_checks(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> list[dict]:
    """五期 A67：超上限按推荐自动处理、抽中待抽检的卡。"""
    p = project_for_member(db, code, user)
    return [card_model.from_confirmation(c) for c in card_cap.queue(db, p)]


@router.post("/{code}/cards/{cid}/spot-check")
def card_spot_check(code: str, cid: int, body: SpotIn, db: Session = Depends(get_db),
                    user: User = Depends(current_user)) -> dict:
    """五期 A67：抽检结论，不通过退回人工（卡重新打开）。"""
    p = project_for_member(db, code, user)
    c = db.get(Confirmation, cid)
    if c is None or c.project_id != p.id:
        raise HTTPException(404, "卡片不存在")
    try:
        return card_model.from_confirmation(card_cap.verdict(db, user, p, c, body.passed))
    except card_cap.CardCapError as e:
        raise HTTPException(e.status, e.detail) from None


@router.get("/{code}/deliverables/{dcode}/sections/{seq}/kb-suggest")
def section_kb_suggest(code: str, dcode: str, seq: int, q: str = Query(default="", max_length=200),
                       db: Session = Depends(get_db), user: User = Depends(current_user)) -> dict:
    p, d = _load(db, code, dcode, user)
    try:
        s = dsvc.require_section(d, seq)
    except dsvc.DeliverableError as e:
        raise HTTPException(e.status, e.detail) from e
    try:
        return kb_suggest.suggest(db, user, p, d, s, q)
    except search.SearchError as e:
        raise HTTPException(e.status, e.detail) from e
