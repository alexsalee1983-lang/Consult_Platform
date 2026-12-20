"""数据表。新增表在这里导出，Alembic 通过 Base.metadata 看到全部表结构。

表结构变更只通过 backend/alembic/versions 下的迁移脚本，不再自动建表。
"""
from .agent import Agent, AgentMdPin, AgentMdVersion, AgentToolGrant, Tool
from .change_order import ChangeOrder
from .client_request import ClientRequest
from .interview import InterviewSchedule
from .key_person import ProjectKeyPerson
from .material import MaterialChase, MaterialReceipt
from .meeting import ConfirmWhere, Meeting, MeetingEvent, MeetingItem, MeetingReturn
from .audit import AuditLog
from .client_doc import ClientAck, ClientSignProof
from .consent import ProjectConsent, SummaryCard
from .customization import Customization
from .deliverable_file import DeliverableFile
from .project_term import ProjectTerm
from .facts import ProjectFact, ProjectFactRevision
from .profile import ProjectProfileValue
from .conversation import ChatLanding, Conversation, Message
from .deliverable import DeliverableSection, SectionVersion
from .evidence import Evidence, ProjectDocument
from .finding import Finding
from .intake import ContractCard, ProjectAuthorization, ProjectNotice
from .job import Job
from .judgment import JudgmentEvent
from .kb import KbAlarm, KbCheckpointNode, KbChunk, KbControl, KbControlCheckpoint, KbControlMapping, KbDeidReport, KbDispatchPack, KbExpertProfile, KbFramework, KbGap, KbItem, KbItemAlias, KbItemLabel, KbItemRelation, KbMapping, KbPracticeDecision, KbReview, KbReviewAssignment, KbSource, KbSourceEvent, KbUpload, KbVersion
from .knowledge_feedback import KnowledgeFeedback
from .quality_incident import QualityIncident, QualityIncidentEvent
from .plan_manday import (ClientMeetingPlan, ClientPreread, ClientProfile, ClientSideTask, GateSignoff, Handover,
                           MandayEntry, PlanVersion)
from .research import ResearchAsk, ResearchCell, ResearchPoint
from .retro import FollowupOpportunity, RetroAnswer
from .review_slide import ReviewSlide
from .edit_version import EditVersion
from .project import Confirmation, Deliverable, Project, ProjectConfig, ProjectDeletion
from .quality import QualityReview, ReviewIssue, ReviewWaiver, SignOff
from .revision_feature import RevisionFeature
from .ask_now import AskNowQuestion, ExtractionInterview
from .extraction import ExtractionQuestion
from .rbac import MemberEvent, ProjectMember, Role, UserRole
from .run import AgentRun, AgentRunStep
from .runtime_config import RuntimeConfigItem, RuntimeConfigVersion
from .survey import D2Basis, SelfEvalPack, SurveyAnswer, SurveyPack, SurveyPrepChange, SurveyPrepItem, SurveyQIssue, SurveyQuestion
from .tasks import TaskItem, TaskReturn, TaskTableVersion
from .proxy import ProxyPeriod
from .usage import LlmUsage
from .user import User

__all__ = ["Agent", "AgentMdPin", "AgentMdVersion", "AgentRun", "AgentRunStep", "AgentToolGrant", "AskNowQuestion", "AuditLog", "ChangeOrder", "ChatLanding", "ClientAck", "ClientMeetingPlan", "ClientPreread", "ClientProfile", "ClientRequest", "ClientSideTask", "ClientSignProof", "ConfirmWhere", "Confirmation", "ContractCard", "Conversation", "Customization", "D2Basis", "Deliverable", "DeliverableFile", "DeliverableSection", "EditVersion", "Evidence", "ExtractionInterview", "ExtractionQuestion", "Finding", "FollowupOpportunity", "GateSignoff", "Handover", "InterviewSchedule", "Job", "JudgmentEvent", "KbAlarm", "KbCheckpointNode", "KbChunk", "KbControl", "KbControlCheckpoint", "KbControlMapping", "KbDeidReport", "KbDispatchPack", "KbExpertProfile", "KbFramework", "KbGap", "KbItem", "KbItemAlias", "KbItemLabel", "KbItemRelation", "KbMapping", "KbPracticeDecision", "KbReview", "KbReviewAssignment", "KbSource", "KbSourceEvent", "KbUpload", "KbVersion", "KnowledgeFeedback", "LlmUsage", "MandayEntry", "MaterialChase", "MaterialReceipt", "Meeting", "MeetingEvent", "MeetingItem", "MeetingReturn", "MemberEvent", "Message", "PlanVersion", "Project", "ProjectAuthorization", "ProjectConfig", "ProjectConsent", "ProjectDeletion", "ProjectDocument", "ProjectFact", "ProjectFactRevision", "ProjectKeyPerson", "ProjectMember", "ProjectNotice", "ProjectProfileValue", "ProjectTerm", "ProxyPeriod", "QualityIncident", "QualityIncidentEvent", "QualityReview", "ResearchAsk", "ResearchCell", "ResearchPoint", "RetroAnswer", "ReviewIssue", "ReviewSlide", "ReviewWaiver", "RevisionFeature", "Role", "RuntimeConfigItem", "RuntimeConfigVersion", "SectionVersion", "SelfEvalPack", "SignOff", "SummaryCard", "SurveyAnswer", "SurveyPack", "SurveyPrepChange", "SurveyPrepItem", "SurveyQIssue", "SurveyQuestion", "TaskItem", "TaskReturn", "TaskTableVersion", "Tool", "User", "UserRole"]
