from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from database import get_db
from . import models, schemas
from authentication.oauth2 import get_current_user
from users import models as user_models
from sqlalchemy import and_

router = APIRouter(prefix="/courses", tags=["Courses"])
def _require_instructor(db: Session, current_user: int):
    user = db.query(user_models.User).filter(user_models.User.id == current_user).first()
    if not user or user.role not in ("instructor", "teacher"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only instructors can do this.",
        )
    return user


def _get_owned_course(db: Session, course_id: int, user):
    course = db.query(models.Course).filter(models.Course.id == course_id).first()
    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    if course.instructor_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only manage your own courses.",
        )
    return course


def _course_summary(db: Session, course):
    enrolled_count = (
        db.query(models.Enrollment).filter(models.Enrollment.course_id == course.id).count()
    )
    return {
        "id": course.id,
        "title": course.title,
        "description": course.description,
        "image_url": course.image_url,
        "pass_mark": course.pass_mark,
        "total_marks": course.total_marks,
        "sections_count": len(course.sections_data) if course.sections_data else 0,
        "enrolled_count": enrolled_count,
    }

def _is_enrolled(db, user_id, course_id):
    return (
        db.query(models.Enrollment)
        .filter(models.Enrollment.user_id == user_id, models.Enrollment.course_id == course_id)
        .first()
        is not None
    )


def _get_progress(db, user_id, course_id):
    return (
        db.query(models.CourseProgress)
        .filter(models.CourseProgress.user_id == user_id, models.CourseProgress.course_id == course_id)
        .first()
    )


def _get_or_create_progress(db, user_id, course_id):
    progress = _get_progress(db, user_id, course_id)
    if not progress:
        progress = models.CourseProgress(
            user_id=user_id, course_id=course_id, completed_sections=[], best_percentage=0, passed=False
        )
        db.add(progress)
        db.flush()
    return progress
@router.post("/full", status_code=status.HTTP_201_CREATED)
def create_full_course(
    course: schemas.FullCourseCreate,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    user = (
        db.query(user_models.User)
        .filter(user_models.User.id == current_user)
        .first()
    )
    if not user or user.role not in ("instructor", "teacher"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only instructors can create courses.",
        )

    new_course = models.Course(
        title=course.title,
        description=course.description,
        image_url=course.image_url,
        pass_mark=course.pass_mark,
        total_marks=course.total_marks,
        sections_data=[s.model_dump() for s in course.sections],
        course_quiz=[q.model_dump() for q in course.course_quiz],
        instructor_id=user.id,
    )
    db.add(new_course)
    db.commit()
    db.refresh(new_course)
    return new_course


@router.post("/", response_model=schemas.CourseResponse, status_code=status.HTTP_201_CREATED)
def create_course(
    course: schemas.CourseCreate,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    new_course = models.Course(
        title=course.title,
        description=course.description,
        instructor_id=current_user,
    )
    db.add(new_course)
    db.commit()
    db.refresh(new_course)
    return new_course


@router.get("/")
def get_all_courses(db: Session = Depends(get_db)):
    results = (
        db.query(models.Course, user_models.User)
        .join(user_models.User, models.Course.instructor_id == user_models.User.id)
        .all()
    )

    return [
        {
            "id": course.id,
            "title": course.title,
            "description": course.description,
            "image": course.image_url,
            "pass_mark": course.pass_mark,
            "total_marks": course.total_marks,
            "sections_count": len(course.sections_data) if course.sections_data else 0,
            "instructor_id": instructor.id,
            "instructor_name": instructor.full_name,
            "instructor_picture": instructor.profile_picture,
        }
        for course, instructor in results
    ]


@router.get("/my-courses", response_model=List[schemas.CourseResponse])
def get_my_enrolled_courses(
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    enrolled_courses = (
        db.query(models.Course)
        .join(models.Enrollment, models.Course.id == models.Enrollment.course_id)
        .filter(models.Enrollment.user_id == current_user)
        .all()
    )
    return enrolled_courses

@router.get("/my-progress")
def get_my_progress(
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    rows = (
        db.query(models.Course, user_models.User, models.CourseProgress)
        .join(models.Enrollment, models.Enrollment.course_id == models.Course.id)
        .join(user_models.User, user_models.User.id == models.Course.instructor_id)
        .outerjoin(
            models.CourseProgress,
            and_(
                models.CourseProgress.course_id == models.Course.id,
                models.CourseProgress.user_id == current_user,
            ),
        )
        .filter(models.Enrollment.user_id == current_user)
        .order_by(models.Enrollment.id.desc())
        .all()
    )
    result = []
    for course, instructor, progress in rows:
        total = len(course.sections_data) if course.sections_data else 0
        done = [i for i in (progress.completed_sections or []) if i < total] if progress else []
        result.append(
            {
                "id": course.id,
                "title": course.title,
                "description": course.description,
                "image_url": course.image_url,
                "instructor_id": instructor.id,
                "instructor_name": instructor.full_name,
                "sections_count": total,
                "completed_count": len(done),
                "percent": round(len(done) / total * 100) if total else 0,
                "best_percentage": progress.best_percentage if progress else 0,
                "passed": bool(progress.passed) if progress else False,
                "last_activity": progress.last_activity.isoformat() if progress and progress.last_activity else None,
            }
        )
    return result

@router.get("/instructor-courses")
def get_instructor_courses(
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    user = (
        db.query(user_models.User)
        .filter(user_models.User.id == current_user)
        .first()
    )
    if not user or user.role not in ("instructor", "teacher"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only instructors can access this dashboard.",
        )

    courses = (
        db.query(models.Course)
        .filter(models.Course.instructor_id == user.id)
        .all()
    )

    result = []
    for c in courses:
        enrolled_count = (
            db.query(models.Enrollment)
            .filter(models.Enrollment.course_id == c.id)
            .count()
        )
        result.append(
            {
                "id": c.id,
                "title": c.title,
                "description": c.description,
                "image_url": c.image_url,
                "pass_mark": c.pass_mark,
                "total_marks": c.total_marks,
                "sections_count": len(c.sections_data) if c.sections_data else 0,
                "enrolled_count": enrolled_count,
            }
        )
    return result


@router.post("/{course_id}/sections", response_model=schemas.SectionResponse, status_code=status.HTTP_201_CREATED)
def create_section(
    course_id: int,
    section: schemas.SectionCreate,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    course = db.query(models.Course).filter(models.Course.id == course_id).first()
    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    if course.instructor_id != current_user:                      
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only add sections to your own courses.")
    new_section = models.Section(
        title=section.title,
        content=section.content,
        course_id=course_id,
    )
    db.add(new_section)
    db.commit()
    db.refresh(new_section)
    return new_section


@router.post("/{section_id}/quizzes", response_model=schemas.QuizResponse, status_code=status.HTTP_201_CREATED)
def create_quiz(
    section_id: int,
    quiz: schemas.QuizCreate,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    section = db.query(models.Section).filter(models.Section.id == section_id).first()
    if not section:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found")
    parent_course = db.query(models.Course).filter(models.Course.id == section.course_id).first()   # <-- add these 3 lines
    if not parent_course or parent_course.instructor_id != current_user:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only add quizzes to your own courses.")

    new_quiz = models.Quiz(
        question_text=quiz.question_text,
        option_a=quiz.option_a,
        option_b=quiz.option_b,
        option_c=quiz.option_c,
        option_d=quiz.option_d,
        correct_answer=quiz.correct_answer,
        section_id=section_id,
    )
    db.add(new_quiz)
    db.commit()
    db.refresh(new_quiz)
    return new_quiz


@router.get("/{course_id}")
def get_course(course_id: int, db: Session = Depends(get_db)):
    course = db.query(models.Course).filter(models.Course.id == course_id).first()
    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    instructor = (
        db.query(user_models.User)
        .filter(user_models.User.id == course.instructor_id)
        .first()
    )
    enrolled_count = (
        db.query(models.Enrollment)
        .filter(models.Enrollment.course_id == course.id)
        .count()
    )

    # Strip correct_answer before sending questions to the browser
    sanitized_sections = [
        {
            "title": sec.get("title", ""),
            "content": sec.get("content", ""),
            "quiz": [
                {
                    "question_text": q.get("question_text", ""),
                    "options": q.get("options", []),
                    "marks": q.get("marks", 0),
                }
                for q in sec.get("quiz", [])
            ],
        }
        for sec in (course.sections_data or [])
    ]

    sanitized_final_quiz = [
        {
            "question_text": q.get("question_text", ""),
            "options": q.get("options", []),
            "marks": q.get("marks", 0),
        }
        for q in (course.course_quiz or [])
    ]

    return {
        "id": course.id,
        "title": course.title,
        "description": course.description,
        "image_url": course.image_url,
        "pass_mark": course.pass_mark if course.pass_mark is not None else 50,
        "total_marks": course.total_marks if course.total_marks is not None else 0,
        "enrolled_count": enrolled_count,
        "instructor": {
            "id": instructor.id if instructor else course.instructor_id,
            "full_name": instructor.full_name if instructor else "Instructor",
            "username": instructor.username if instructor else "",
            "official_title": instructor.official_title if instructor else "",
            "profile_picture": instructor.profile_picture if instructor else None,
        },
        "sections": sanitized_sections,
        "course_quiz": sanitized_final_quiz,
    }


@router.get("/{course_id}/enrollment-status")
def check_enrollment_status(
    course_id: int,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    enrolled = (
        db.query(models.Enrollment)
        .filter(
            models.Enrollment.course_id == course_id,
            models.Enrollment.user_id == current_user,
        )
        .first()
    )
    return {"enrolled": enrolled is not None}


@router.post("/{course_id}/grade")
def grade_course_assessment(
    course_id: int,
    submission: schemas.CourseGradeSubmission,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    course = db.query(models.Course).filter(models.Course.id == course_id).first()
    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    earned_marks = 0
    total_possible = 0
    section_results = {}
    final_results = {}

    for s_idx, sec in enumerate(course.sections_data or []):
        for q_idx, q in enumerate(sec.get("quiz", [])):
            key = f"{s_idx}-{q_idx}"
            selected = submission.section_answers.get(key)
            correct = int(q.get("correct_answer", 0))
            marks = int(q.get("marks", 0))
            total_possible += marks

            is_correct = selected is not None and int(selected) == correct
            if is_correct:
                earned_marks += marks

            section_results[key] = {
                "selected": selected,
                "correct_answer": correct,
                "is_correct": is_correct,
                "marks_earned": marks if is_correct else 0,
                "marks_possible": marks,
            }

    for q_idx, q in enumerate(course.course_quiz or []):
        key = str(q_idx)
        selected = submission.final_answers.get(key)
        correct = int(q.get("correct_answer", 0))
        marks = int(q.get("marks", 0))
        total_possible += marks

        is_correct = selected is not None and int(selected) == correct
        if is_correct:
            earned_marks += marks

        final_results[key] = {
            "selected": selected,
            "correct_answer": correct,
            "is_correct": is_correct,
            "marks_earned": marks if is_correct else 0,
            "marks_possible": marks,
        }

    percentage = round((earned_marks / total_possible) * 100) if total_possible > 0 else 100
    pass_mark = course.pass_mark if course.pass_mark is not None else 50
    passed = percentage >= pass_mark
    if _is_enrolled(db, current_user, course_id):
        progress = _get_or_create_progress(db, current_user, course_id)
        progress.best_percentage = max(progress.best_percentage or 0, percentage)
        progress.passed = bool(progress.passed) or passed
        db.commit()

    return {
        "earned_marks": earned_marks,
        "total_marks": total_possible,
        "percentage": percentage,
        "pass_mark": pass_mark,
        "passed": passed,
        "section_results": section_results,
        "final_results": final_results,
    }


@router.post("/{course_id}/enroll", response_model=schemas.EnrollmentResponse, status_code=status.HTTP_201_CREATED)
def enroll_in_course(
    course_id: int,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    course = db.query(models.Course).filter(models.Course.id == course_id).first()
    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")

    existing_enrollment = (
        db.query(models.Enrollment)
        .filter(
            models.Enrollment.course_id == course_id,
            models.Enrollment.user_id == current_user,
        )
        .first()
    )
    if existing_enrollment:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You are already enrolled in this course",
        )

    new_enrollment = models.Enrollment(
        user_id=current_user,
        course_id=course_id,
    )
    db.add(new_enrollment)
    db.commit()
    db.refresh(new_enrollment)
    return new_enrollment


@router.post("/quizzes/{quiz_id}/submit")
def submit_quiz_answer(
    quiz_id: int,
    submission: schemas.QuizSubmission,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    quiz = db.query(models.Quiz).filter(models.Quiz.id == quiz_id).first()
    if not quiz:
        raise HTTPException(status_code=404, detail="Quiz not found")

    is_correct = submission.student_answer.upper() == quiz.correct_answer.upper()
    if is_correct:
        return {"status": "success", "message": "Correct! Great job.", "correct": True}
    return {
        "status": "failed",
        "message": f"Incorrect. The right answer was {quiz.correct_answer}.",
        "correct": False,
    }


@router.post("/sections/{section_id}/submit-quiz")
def submit_section_quiz(
    section_id: int,
    submission: schemas.SectionQuizSubmission,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    questions = db.query(models.Quiz).filter(models.Quiz.section_id == section_id).all()
    if not questions:
        raise HTTPException(status_code=404, detail="No questions found for this section")

    answer_key = {q.id: q.correct_answer.upper() for q in questions}
    correct_count = 0

    for item in submission.answers:
        correct_ans = answer_key.get(item.quiz_id)
        if correct_ans and item.student_answer.upper() == correct_ans:
            correct_count += 1

    total_questions = len(questions)
    final_percentage = int((correct_count / total_questions) * 100)

    new_grade = models.SectionGrade(
        user_id=current_user,
        section_id=section_id,
        score=final_percentage,
    )
    db.add(new_grade)
    db.commit()
    db.refresh(new_grade)

    return {
        "status": "success",
        "message": f"You got {correct_count} out of {total_questions} correct.",
        "score_percentage": final_percentage,
    }

@router.get("/{course_id}/edit")
def get_course_for_editing(
    course_id: int,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    user = _require_instructor(db, current_user)
    course = _get_owned_course(db, course_id, user)

    def question(q):
        try:
            correct = int(q.get("correct_answer", 0))
        except (TypeError, ValueError):
            correct = 0
        return {
            "question_text": q.get("question_text", ""),
            "options": q.get("options", ["", "", "", ""]),
            "correct_answer": correct,
            "marks": q.get("marks", 5),
        }

    return {
        "id": course.id,
        "title": course.title,
        "description": course.description,
        "image_url": course.image_url,
        "pass_mark": course.pass_mark if course.pass_mark is not None else 50,
        "total_marks": course.total_marks if course.total_marks is not None else 0,
        "sections": [
            {
                "title": sec.get("title", ""),
                "content": sec.get("content", ""),
                "quiz": [question(q) for q in sec.get("quiz", [])],
            }
            for sec in (course.sections_data or [])
        ],
        "course_quiz": [question(q) for q in (course.course_quiz or [])],
    }


@router.put("/{course_id}")
def update_course(
    course_id: int,
    course: schemas.FullCourseCreate,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    user = _require_instructor(db, current_user)
    db_course = _get_owned_course(db, course_id, user)

    db_course.title = course.title
    db_course.description = course.description
    db_course.image_url = course.image_url
    db_course.pass_mark = course.pass_mark
    db_course.total_marks = course.total_marks
    db_course.sections_data = [s.model_dump() for s in course.sections]
    db_course.course_quiz = [q.model_dump() for q in course.course_quiz]

    db.commit()
    db.refresh(db_course)
    return _course_summary(db, db_course)


@router.delete("/{course_id}")
def delete_course(
    course_id: int,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    user = _require_instructor(db, current_user)
    db_course = _get_owned_course(db, course_id, user)

    db.query(models.Enrollment).filter(models.Enrollment.course_id == course_id).delete(
        synchronize_session=False
    )

    section_ids = [
        row[0]
        for row in db.query(models.Section.id).filter(models.Section.course_id == course_id).all()
    ]
    if section_ids:
        db.query(models.SectionGrade).filter(
            models.SectionGrade.section_id.in_(section_ids)
        ).delete(synchronize_session=False)
        db.query(models.Quiz).filter(models.Quiz.section_id.in_(section_ids)).delete(
            synchronize_session=False
        )
        db.query(models.Section).filter(models.Section.id.in_(section_ids)).delete(
            synchronize_session=False
        )

    db.delete(db_course)
    db.commit()
    return {"message": f"Course {course_id} deleted successfully"}


@router.get("/{course_id}/students")
def get_course_students(
    course_id: int,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    user = _require_instructor(db, current_user)
    _get_owned_course(db, course_id, user)

    students = (
        db.query(user_models.User)
        .join(models.Enrollment, models.Enrollment.user_id == user_models.User.id)
        .filter(models.Enrollment.course_id == course_id)
        .all()
    )
    return [
        {
            "id": s.id,
            "full_name": s.full_name,
            "username": s.username,
            "profile_picture": getattr(s, "profile_picture", None),
        }
        for s in students
    ]

@router.get("/{course_id}/progress")
def get_course_progress(
    course_id: int,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    enrolled = _is_enrolled(db, current_user, course_id)
    progress = _get_progress(db, current_user, course_id) if enrolled else None
    return {
        "enrolled": enrolled,
        "completed_sections": list(progress.completed_sections or []) if progress else [],
        "best_percentage": progress.best_percentage if progress else 0,
        "passed": bool(progress.passed) if progress else False,
    }


@router.post("/{course_id}/sections/{section_index}/complete")
def mark_section_complete(
    course_id: int,
    section_index: int,
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    course = db.query(models.Course).filter(models.Course.id == course_id).first()
    if not course:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    total = len(course.sections_data) if course.sections_data else 0
    if section_index < 0 or section_index >= total:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found")
    if not _is_enrolled(db, current_user, course_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Enroll in this course first.")

    progress = _get_or_create_progress(db, current_user, course_id)
    done = set(progress.completed_sections or [])
    done.add(section_index)
    progress.completed_sections = sorted(done)   # assign a NEW list so SQLAlchemy sees the change
    db.commit()
    return {"completed_sections": progress.completed_sections}