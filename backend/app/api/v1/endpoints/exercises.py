from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional

from app.dependencies import get_db, get_current_student, get_current_teacher, get_lesson_editor
from app.services import exercise_service
from app.schemas.exercise import (
    ExerciseCreate, ExerciseUpdate, ExerciseRead,
    ExerciseSubmitRequest, ExerciseSubmissionRead,
    ExerciseReorderRequest, ExerciseEditorRead
)
from app.models.user import Student

router = APIRouter()


def _translate_exercise_dto(dto, lang: Optional[str]) -> None:
    """Apply in-memory translations for one exercise. No DB or AI calls."""
    if not lang or lang == "uz":
        return
    from app.services import translation_store as ts
    for field_name in ("title", "description", "hint", "drag_items", "options"):
        tr = ts.get("exercise", dto.id, lang, field_name)
        if tr:
            setattr(dto, field_name, tr)


async def _require_lesson_exercise(db: AsyncSession, lesson_id: int, exercise_id: int) -> None:
    """404 unless the exercise belongs to the lesson in the URL."""
    exercise = await exercise_service.get_exercise_by_id(db, exercise_id)
    if not exercise or exercise.lesson_id != lesson_id:
        raise HTTPException(status_code=404, detail="Mashq topilmadi")


@router.get("/{lesson_id}/exercises", response_model=List[ExerciseRead])
async def get_exercises(
        lesson_id: int,
        lang: Optional[str] = None,
        db: AsyncSession = Depends(get_db),
):
    """Dars mashqlari — GET /courses/{course_id}/lessons/{lesson_id}/exercises"""
    exercises = await exercise_service.get_exercises_by_lesson(db, lesson_id)
    if lang and lang != "uz":
        from app.schemas.exercise import ExerciseRead
        dtos = [ExerciseRead.model_validate(e) for e in exercises]
        for dto in dtos:
            _translate_exercise_dto(dto, lang)
        return dtos
    return exercises


@router.post("/{lesson_id}/exercises", response_model=ExerciseRead)
async def create_exercise(
        lesson_id: int,
        data: ExerciseCreate,
        current_teacher: Student = Depends(get_lesson_editor),
        db: AsyncSession = Depends(get_db)
):
    """Yangi mashq qo'shish — POST /courses/{course_id}/lessons/{lesson_id}/exercises"""
    return await exercise_service.create_exercise(db, lesson_id, data)


@router.get("/{lesson_id}/exercises/editor", response_model=List[ExerciseEditorRead])
async def get_exercises_for_editor(
        course_id: int,
        lesson_id: int,
        current_teacher: Student = Depends(get_lesson_editor),
        db: AsyncSession = Depends(get_db),
):
    """Full rows (answer keys included) for the teacher lesson editor only."""
    from app.models.exercise import Exercise
    from app.models.lesson import Lesson
    lesson = (await db.execute(select(Lesson).where(Lesson.id == lesson_id))).scalar_one_or_none()
    if not lesson or lesson.course_id != course_id:
        raise HTTPException(status_code=404, detail="Dars topilmadi")
    rows = await db.execute(
        select(Exercise).where(Exercise.lesson_id == lesson_id).order_by(Exercise.order, Exercise.id)
    )
    return rows.scalars().all()


# ⚠️ MUHIM: /reorder static route {exercise_id} dan OLDIN turishi SHART
@router.patch("/{lesson_id}/exercises/reorder")
async def reorder_exercises(
        lesson_id: int,
        data: ExerciseReorderRequest,
        current_teacher: Student = Depends(get_lesson_editor),
        db: AsyncSession = Depends(get_db)
):
    """
    Ikkita mashqning tartib raqamini (order) almashtirish.
    PATCH /courses/{course_id}/lessons/{lesson_id}/exercises/reorder
    Body: { "exercise_id_1": 3, "exercise_id_2": 5 }
    """
    success = await exercise_service.reorder_exercises(
        db, lesson_id, data.exercise_id_1, data.exercise_id_2
    )
    if not success:
        raise HTTPException(
            status_code=404,
            detail="Mashqlar topilmadi yoki ikkalasi ham shu darsga tegishli emas"
        )
    return {"message": "Tartib muvaffaqiyatli almashtirildi"}


@router.get("/{lesson_id}/exercises/progress")
async def get_course_progress(
        lesson_id: int,
        course_id: int,
        db: AsyncSession = Depends(get_db),
        current_student: Student = Depends(get_current_student)
):
    """Course progress foizi"""
    from sqlalchemy import func
    from app.models.lesson import Lesson
    from app.models.exercise import Exercise, ExerciseSubmission

    total = await db.execute(
        select(func.count(Exercise.id))
        .join(Lesson, Lesson.id == Exercise.lesson_id)
        .where(Lesson.course_id == course_id, Exercise.is_active == True)
    )
    total_count = total.scalar() or 0

    completed = await db.execute(
        select(func.count(ExerciseSubmission.exercise_id.distinct()))
        .join(Exercise, Exercise.id == ExerciseSubmission.exercise_id)
        .join(Lesson, Lesson.id == Exercise.lesson_id)
        .where(
            Lesson.course_id == course_id,
            ExerciseSubmission.student_id == current_student.id,
            ExerciseSubmission.is_correct == True
        )
    )
    completed_count = completed.scalar() or 0

    progress = round((completed_count / total_count * 100), 1) if total_count > 0 else 0
    return {
        "course_id": course_id,
        "total_exercises": total_count,
        "completed_exercises": completed_count,
        "progress_percent": progress
    }


# ⚠️ {exercise_id} li routelar REORDER dan KEYIN keladi
@router.get("/{lesson_id}/exercises/{exercise_id}", response_model=ExerciseRead)
async def get_exercise(lesson_id: int, exercise_id: int, db: AsyncSession = Depends(get_db)):
    """Bitta mashq — GET /courses/{course_id}/lessons/{lesson_id}/exercises/{exercise_id}"""
    exercise = await exercise_service.get_exercise_by_id(db, exercise_id)
    if not exercise:
        raise HTTPException(status_code=404, detail="Mashq topilmadi")
    return exercise


@router.put("/{lesson_id}/exercises/{exercise_id}", response_model=ExerciseRead)
async def update_exercise(
        lesson_id: int,
        exercise_id: int,
        data: ExerciseUpdate,
        current_teacher: Student = Depends(get_lesson_editor),
        db: AsyncSession = Depends(get_db)
):
    """Mashqni yangilash — PUT /courses/{course_id}/lessons/{lesson_id}/exercises/{exercise_id}"""
    await _require_lesson_exercise(db, lesson_id, exercise_id)
    return await exercise_service.update_exercise(db, exercise_id, data)


@router.delete("/{lesson_id}/exercises/{exercise_id}")
async def delete_exercise(
        lesson_id: int,
        exercise_id: int,
        current_teacher: Student = Depends(get_lesson_editor),
        db: AsyncSession = Depends(get_db)
):
    """Mashqni o'chirish — DELETE /courses/{course_id}/lessons/{lesson_id}/exercises/{exercise_id}"""
    await _require_lesson_exercise(db, lesson_id, exercise_id)
    result = await exercise_service.delete_exercise(db, exercise_id)
    if not result:
        raise HTTPException(status_code=404, detail="Mashq topilmadi")
    return {"message": "Mashq o'chirildi"}


@router.post("/{lesson_id}/exercises/{exercise_id}/submit", response_model=ExerciseSubmissionRead)
async def submit_exercise(
        lesson_id: int,
        exercise_id: int,
        data: ExerciseSubmitRequest,
        current_student: Student = Depends(get_current_student),
        db: AsyncSession = Depends(get_db)
):
    """Mashqqa javob berish — POST /courses/{course_id}/lessons/{lesson_id}/exercises/{exercise_id}/submit"""
    return await exercise_service.submit_exercise(db, exercise_id, current_student.id, data)


@router.get("/{lesson_id}/exercises/{exercise_id}/my-submissions", response_model=List[ExerciseSubmissionRead])
async def my_submissions(
        lesson_id: int,
        exercise_id: int,
        current_student: Student = Depends(get_current_student),
        db: AsyncSession = Depends(get_db)
):
    """Mening javoblarim — GET /courses/{course_id}/lessons/{lesson_id}/exercises/{exercise_id}/my-submissions"""
    return await exercise_service.get_my_submissions(db, current_student.id, exercise_id)
