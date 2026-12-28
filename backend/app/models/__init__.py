from app.models.audit import AuditLog
from app.models.base import Base
from app.models.campus import CampusChunk, ExamEntry, TimetableEntry
from app.models.chat import ChatMessage, Conversation
from app.models.class_update import ClassUpdate
from app.models.curriculum import CurriculumChunk, CurriculumCourse, CurriculumPrerequisite
from app.models.document import Document
from app.models.event import Event, EventMail, MailSender
from app.models.notice import Notice, NoticeChunk, NoticeExtractedAction, StudentReminder
from app.models.pyq import PyqPaper, PyqQuestion
from app.models.study import StudyTopic
from app.models.user import User

__all__ = [
    "AuditLog",
    "Base",
    "CampusChunk",
    "ChatMessage",
    "ClassUpdate",
    "Conversation",
    "CurriculumChunk",
    "CurriculumCourse",
    "CurriculumPrerequisite",
    "Document",
    "Event",
    "EventMail",
    "ExamEntry",
    "MailSender",
    "Notice",
    "NoticeChunk",
    "NoticeExtractedAction",
    "PyqPaper",
    "PyqQuestion",
    "StudentReminder",
    "StudyTopic",
    "TimetableEntry",
    "User",
]
