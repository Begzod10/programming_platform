# app/db/base.py
# Centralizes model imports so Base.metadata sees every table — required for
# Base.metadata.create_all() and for Alembic autogeneration to work correctly.

from app.db.base_class import Base

from app.models.user import Student
from app.models.category import Category
from app.models.course import Course
from app.models.project import Project, ProjectLike
from app.models.submission import Submission
from app.models.ranking import Ranking
from app.models.degree import Degree
from app.models.student_degree import StudentDegree
from app.models.achievement import Achievement
from app.models.student_achievement import StudentAchievement, CourseCertificate
from app.models.lesson import Lesson, LessonCompletion
from app.models.lesson_file import LessonFile
from app.models.group import Group
from app.models.exercise import Exercise, ExerciseSubmission
from app.models.quiz import Quiz, Question, StudentQuizResult
from app.models.video_watch import VideoWatch
from app.models.dictionary import UserDictionary, PracticeSession, DictionaryWordCheck
from app.models.lesson_feedback import LessonFeedback
from app.models.translation_cache import TranslationCache
from app.models.team_game import GameSession, GameTeam, GameTeamMember, GameQuestion, GameAnswer
from app.models.game_session_snapshot import GameSessionSnapshot
from app.models.lesson_question import LessonQuestion
from app.models.store import (
    StoreItem,
    WalletLedgerEntry,
    StudentPurchase,
    StudentInventoryItem,
)
from app.models.early_learning import (
    EarlyModule, EarlyActivity, EarlyActivityCompletion, EarlyStickerAward,
    EarlyActivityLevelCompletion, EarlyActivityLevelDailyStars,
)
from app.models.error_log import AppErrorLog
from app.models.duel_stat import DuelStat
from app.models.summative import SummativeAttempt, SummativeReopen, SummativeSet
from app.models.teacher_penalty import TeacherPenalty  # noqa: F401  registers the table for create_all
from app.models.project import ProjectViolation  # noqa: F401  registers the table for create_all
from app.models.code_check import ProjectCodeCheck  # noqa: F401  registers the table for create_all
from app.models.team_project import (
    TeamProject,
    TeamProjectTeam,
    TeamProjectMember,
    TeamProjectTask,
    TeamProjectPeerRating,
    TeamProjectEvent,
)
from app.models.daily_quota import (  # noqa: F401  registers tables for create_all
    QuotaConfig,
    StudentDailyProgress,
    PenaltyLog,
    StreakTracker,
    StreakBonusLog,
)
from app.models.telegram_chat import (  # noqa: F401  registers tables for create_all
    TelegramChat,
    TelegramChatStudent,
    TelegramLinkCode,
)
from app.models.code_task import CodeTask, CodeTaskSubmission  # noqa: F401  registers tables for create_all
from app.models.fullstack import FullStackDefense, FullStackCertificate, FullStackGitCheck, FullStackCapstone  # noqa: F401  registers tables for create_all
from app.models.lesson_project_draft import LessonProjectDraft  # noqa: F401  registers the table for create_all
from app.models.pc_control import (  # noqa: F401  registers tables for create_all
    PcDevice,
    PcAllowlist,
    PcSession,
    PcUsageEvent,
    PcCommand,
    PcMaintenanceCode,
)

__all__ = [
    "Base",
    "Student",
    "Category",
    "Course",
    "Project",
    "ProjectLike",
    "Submission",
    "Ranking",
    "Degree",
    "StudentDegree",
    "Achievement",
    "StudentAchievement",
    "CourseCertificate",
    "Exercise",
    "ExerciseSubmission",
    "Lesson",
    "LessonCompletion",
    "LessonFile",
    "Group",
    "Quiz",
    "Question",
    "StudentQuizResult",
    "VideoWatch",
    "UserDictionary",
    "PracticeSession",
    "DictionaryWordCheck",
    "LessonFeedback",
    "TranslationCache",
    "GameSession",
    "GameTeam",
    "GameTeamMember",
    "GameQuestion",
    "GameAnswer",
    "LessonQuestion",
    "StoreItem",
    "WalletLedgerEntry",
    "StudentPurchase",
    "StudentInventoryItem",
    "EarlyModule",
    "EarlyActivity",
    "EarlyActivityCompletion",
    "EarlyActivityLevelCompletion",
    "EarlyActivityLevelDailyStars",
    "AppErrorLog",
    "TeamProject",
    "TeamProjectTeam",
    "TeamProjectMember",
    "TeamProjectTask",
    "TeamProjectPeerRating",
    "TeamProjectEvent",
    "QuotaConfig",
    "StudentDailyProgress",
    "PenaltyLog",
    "StreakTracker",
    "StreakBonusLog",
]
