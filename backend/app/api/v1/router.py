from fastapi import APIRouter
from app.api.v1.endpoints import (
    students,
    projects,
    auth,
    rankings,
    degrees,
    achievements,
    categories,
    courses,
    quizzes,
    lessons,
    groups,
    flows,
    exercises,
    ai_review,
    lesson_feedback,
)
from app.api.v1.endpoints.teacher import students as teacher_students
from app.api.v1.endpoints.teacher import statistics as teacher_statistics
from app.api.v1.endpoints.teacher import course_access as teacher_course_access
from app.api.v1.endpoints.teacher import activity_analytics
from app.api.v1.endpoints.teacher import error_log as teacher_error_log
from app.api.v1.endpoints.teacher import penalties as teacher_penalties
from app.api.v1.endpoints.teacher import telegram as teacher_telegram
from app.api.v1.endpoints.teacher import pc_control as teacher_pc_control
from app.api.v1.endpoints import code_checks
from app.api.v1.endpoints import code_tasks
from app.api.v1.endpoints.teacher import code_tasks as teacher_code_tasks
from app.api.v1.endpoints import translations_admin
from app.api.v1.endpoints import dictionary
from app.api.v1.endpoints import practice as dict_practice
from app.api.v1.endpoints import team_game_session, team_game_session_reports, team_game_questions
from app.api.v1.endpoints import team_project
from app.api.v1.endpoints import fullstack
from app.api.v1.endpoints import lesson_questions
from app.api.v1.endpoints import parent
from app.api.v1.endpoints import bot_stats
from app.api.v1.endpoints import bot_telegram
from app.api.v1.endpoints import store
from app.api.v1.endpoints import early_learning
from app.api.v1.endpoints import duel, summative
from app.api.v1.endpoints import classroom_integration
from app.api.v1.endpoints import notifications
from app.api.v1.endpoints import daily_quota
from app.api.v1.endpoints import pc_device
from fastapi import Depends
api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["Auth"])
api_router.include_router(students.router, prefix="/student", tags=["Students"])
api_router.include_router(projects.router, prefix="/project", tags=["Projects"])
api_router.include_router(courses.router, prefix="/courses", tags=["Course"])
api_router.include_router(categories.router, prefix="/categories", tags=["Categories"])
api_router.include_router(rankings.router, prefix="/rankings", tags=["Ranking"])
api_router.include_router(degrees.router, prefix="/degrees", tags=["Degree"])
api_router.include_router(achievements.router, prefix="/achievements", tags=["Achievements"])
api_router.include_router(lessons.router, prefix="", tags=["Lessons"])
api_router.include_router(quizzes.router, prefix="/quizzes", tags=["Quizzes"])
api_router.include_router(groups.router, prefix="/groups", tags=["Groups"])
api_router.include_router(flows.router, prefix="/flows", tags=["Flows"])
api_router.include_router(exercises.router, prefix="/courses/{course_id}/lessons", tags=["Exercises"])
api_router.include_router(ai_review.router, prefix="/ai", tags=["AI Review"])
api_router.include_router(teacher_students.router, prefix="/teacher/students", tags=["Teacher - Students"])
api_router.include_router(teacher_statistics.router, prefix="/teacher", tags=["Teacher - Statistics"])
api_router.include_router(teacher_course_access.router, prefix="/teacher/courses", tags=["Teacher - Course Access"])
api_router.include_router(dictionary.router, prefix="/dictionary", tags=["dictionary"])
api_router.include_router(dict_practice.router, prefix="/dictionary/practice", tags=["dictionary-practice"])
api_router.include_router(lesson_feedback.router, prefix="", tags=["Lesson Feedback"])
# The reports router goes FIRST: its fixed path GET /game-sessions/completed-today (the parent bot's daily job) must be
# matched before team_game_session's GET /game-sessions/{session_id}, which would swallow it and answer 401 "Not
# authenticated" (broken since the 11 Sep split, so the bot's 20:00 game list never loaded).
api_router.include_router(team_game_session_reports.router, prefix="/game-sessions", tags=["Team Game"])
api_router.include_router(team_game_session.router, prefix="/game-sessions", tags=["Team Game"])
api_router.include_router(team_game_questions.router, prefix="/game-sessions", tags=["Team Game"])
api_router.include_router(lesson_questions.router, prefix="", tags=["Lesson Questions"])
api_router.include_router(parent.router, prefix="/parent", tags=["Parent MiniApp"])
api_router.include_router(activity_analytics.router, prefix="/teacher/activity", tags=["Teacher Activity"])
api_router.include_router(bot_stats.router, prefix="/bot", tags=["Bot Stats"])
api_router.include_router(bot_telegram.router, prefix="/bot", tags=["Bot Telegram"])
api_router.include_router(store.router, prefix="/store", tags=["Store"])
api_router.include_router(
    early_learning.router, prefix="/early-learning", tags=["Early Learning"],
)
# NOTE: the daily-quota gate is applied per-route inside early_learning.py —
# a router-wide gate would also lock the guest /public/* routes (401).
# NOTE: the duel router carries a token-auth WebSocket route, so it is NOT
# blanket-gated here (an HTTP-header dependency would break the WS handshake).
# The quota lock is applied per-action inside duel.py instead.
api_router.include_router(duel.router, prefix="/duels", tags=["Duels"])
api_router.include_router(summative.router, prefix="/summative", tags=["Summative"])
api_router.include_router(teacher_error_log.router, prefix="/teacher/error-log", tags=["Teacher - Error Log"])
api_router.include_router(translations_admin.router, prefix="/admin", tags=["Admin"])
api_router.include_router(teacher_penalties.router, prefix="/teacher/penalties", tags=["Teacher - Penalties"])
api_router.include_router(teacher_telegram.router, prefix="/teacher/telegram", tags=["Teacher - Telegram"])
api_router.include_router(teacher_pc_control.router, prefix="/teacher/pc", tags=["Teacher - PC Control"])
api_router.include_router(code_checks.router, prefix="/code-checks", tags=["Code Checks"])
api_router.include_router(code_checks.teacher_router, prefix="/teacher/code-checks", tags=["Teacher - Code Checks"])
api_router.include_router(teacher_code_tasks.router, prefix="/teacher/code-tasks", tags=["Teacher - Code Tasks"])
api_router.include_router(code_tasks.router, prefix="/code-tasks", tags=["Code Tasks"])
api_router.include_router(team_project.router, prefix="/team-projects", tags=["Team Projects"])
api_router.include_router(fullstack.router, prefix="/fullstack", tags=["Full Stack"])
api_router.include_router(classroom_integration.router, prefix="/integrations", tags=["Classroom Integration"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["Notifications"])
api_router.include_router(daily_quota.router, prefix="/daily", tags=["Daily Quota"])
api_router.include_router(pc_device.router, prefix="/pc", tags=["PC Device"])
