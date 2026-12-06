
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from database import get_db
from users import models as user_models
from courses import models as course_models
# If your project keeps get_current_user somewhere else, change ONLY this line:
from authentication.oauth2 import get_current_user

router = APIRouter(prefix="/admin", tags=["Admin"])

STAFF_ROLES = ("instructor", "teacher")
ALLOWED_ROLES = {"student", "instructor", "teacher", "admin"}



# Guard: every route below depends on this. It checks the DATABASE each
# time, so a demoted or deactivated admin loses access immediately.

def require_admin(
    db: Session = Depends(get_db),
    current_user: int = Depends(get_current_user),
):
    user = db.query(user_models.User).filter(user_models.User.id == current_user).first()
    if not user or user.role != "admin" or not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admins only.")
    return user


def _user_row(u):
    return {
        "id": u.id,
        "full_name": u.full_name,
        "username": u.username,
        "email": u.email,
        "role": u.role,
        "is_active": bool(u.is_active),
        "official_title": u.official_title,
        "bio": u.bio,
        "profile_picture": u.profile_picture,
        "last_login": u.last_login.isoformat() if u.last_login else None,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }


def _page(query, page: int, limit: int):
    total = query.count()
    items = query.offset((page - 1) * limit).limit(limit).all()
    return total, items


def _delete_course_rows(db: Session, course_id: int):
    """Same clean-up the instructor delete route does."""
    M = course_models
    db.query(M.Enrollment).filter(M.Enrollment.course_id == course_id).delete(synchronize_session=False)
    section_ids = [r[0] for r in db.query(M.Section.id).filter(M.Section.course_id == course_id).all()]
    if section_ids:
        db.query(M.SectionGrade).filter(M.SectionGrade.section_id.in_(section_ids)).delete(synchronize_session=False)
        db.query(M.Quiz).filter(M.Quiz.section_id.in_(section_ids)).delete(synchronize_session=False)
        db.query(M.Section).filter(M.Section.id.in_(section_ids)).delete(synchronize_session=False)
    db.query(M.Course).filter(M.Course.id == course_id).delete(synchronize_session=False)



# Overview

@router.get("/stats")
def stats(db: Session = Depends(get_db), admin=Depends(require_admin)):
    U, L, C, E = user_models.User, user_models.LoginEvent, course_models.Course, course_models.Enrollment

    def count_role(*roles):
        return db.query(U).filter(U.role.in_(roles)).count()

    now = datetime.now(timezone.utc)
    starts = {
        "today": now.replace(hour=0, minute=0, second=0, microsecond=0),
        "week": now - timedelta(days=7),
        "month": now - timedelta(days=30),
    }

    def unique_logins(since, roles=None):
        q = db.query(func.count(func.distinct(L.user_id))).filter(L.logged_in_at >= since)
        if roles:
            q = q.join(U, U.id == L.user_id).filter(U.role.in_(roles))
        return q.scalar() or 0

    logins = {
        key: {
            "all": unique_logins(since),
            "students": unique_logins(since, ("student",)),
            "instructors": unique_logins(since, STAFF_ROLES),
        }
        for key, since in starts.items()
    }

    recent_users = db.query(U).order_by(U.id.desc()).limit(6).all()
    recent_courses = db.query(C).order_by(C.id.desc()).limit(6).all()
    owner = {u.id: u.full_name for u in db.query(U).filter(U.id.in_([c.instructor_id for c in recent_courses])).all()} if recent_courses else {}

    return {
        "totals": {
            "users": db.query(U).count(),
            "students": count_role("student"),
            "instructors": count_role(*STAFF_ROLES),
            "admins": count_role("admin"),
            "courses": db.query(C).count(),
            "enrollments": db.query(E).count(),
        },
        "logins": logins,
        "recent_users": [
            {"id": u.id, "full_name": u.full_name, "username": u.username, "role": u.role,
             "created_at": u.created_at.isoformat() if u.created_at else None}
            for u in recent_users
        ],
        "recent_courses": [
            {"id": c.id, "title": c.title, "instructor_name": owner.get(c.instructor_id, "Unknown")}
            for c in recent_courses
        ],
    }



# Users

@router.get("/users")
def list_users(
    search: str = "",
    role: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    U = user_models.User
    q = db.query(U)
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.filter(or_(U.full_name.ilike(like), U.username.ilike(like), U.email.ilike(like)))
    if role == "instructor":
        q = q.filter(U.role.in_(STAFF_ROLES))
    elif role:
        q = q.filter(U.role == role)
    total, items = _page(q.order_by(U.id.desc()), page, limit)
    return {"total": total, "items": [_user_row(u) for u in items]}


@router.get("/users/{user_id}")
def get_user_detail(user_id: int, db: Session = Depends(get_db), admin=Depends(require_admin)):
    u = db.query(user_models.User).filter(user_models.User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    E, C = course_models.Enrollment, course_models.Course
    enrolled = (
        db.query(C.id, C.title, E.id)
        .join(E, E.course_id == C.id)
        .filter(E.user_id == user_id)
        .all()
    )
    owned = db.query(C).filter(C.instructor_id == user_id).all()
    data = _user_row(u)
    data["enrollments"] = [{"enrollment_id": e_id, "course_id": cid, "title": title} for cid, title, e_id in enrolled]
    data["courses"] = [{"id": c.id, "title": c.title} for c in owned]
    return data


class AdminUserUpdate(BaseModel):
    full_name: Optional[str] = None
    username: Optional[str] = None
    email: Optional[EmailStr] = None
    official_title: Optional[str] = None
    bio: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    clear_picture: bool = False


def _other_active_admins(db: Session, user_id: int) -> int:
    U = user_models.User
    return db.query(U).filter(U.role == "admin", U.is_active.is_(True), U.id != user_id).count()


@router.put("/users/{user_id}")
def admin_update_user(
    user_id: int,
    body: AdminUserUpdate,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    U = user_models.User
    u = db.query(U).filter(U.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")

    data = body.model_dump(exclude_unset=True)

    for field in ("full_name", "username"):
        if field in data:
            value = (data[field] or "").strip()
            if not value:
                raise HTTPException(status_code=422, detail=f"{field.replace('_', ' ').capitalize()} cannot be empty")
            data[field] = value

    if "username" in data and data["username"] != u.username:
        if db.query(U).filter(U.username == data["username"], U.id != user_id).first():
            raise HTTPException(status_code=409, detail="That username is already taken")
    if "email" in data and data["email"] and data["email"] != u.email:
        if db.query(U).filter(U.email == data["email"], U.id != user_id).first():
            raise HTTPException(status_code=409, detail="That email is already in use")

    if "role" in data:
        if data["role"] not in ALLOWED_ROLES:
            raise HTTPException(status_code=422, detail="Invalid role")
        # never let the platform end up with no active admin
        if u.role == "admin" and data["role"] != "admin" and _other_active_admins(db, user_id) == 0:
            raise HTTPException(status_code=400, detail="You can't remove the last admin")

    if data.get("is_active") is False and u.role == "admin" and _other_active_admins(db, user_id) == 0:
        raise HTTPException(status_code=400, detail="You can't deactivate the last admin")

    for field in ("full_name", "username", "official_title", "bio", "role"):
        if field in data:
            setattr(u, field, data[field])
    if data.get("email"):
        u.email = data["email"]
    if "is_active" in data and data["is_active"] is not None:
        u.is_active = data["is_active"]
    if data.get("clear_picture"):
        u.profile_picture = None

    db.commit()
    db.refresh(u)
    return _user_row(u)


@router.delete("/users/{user_id}")
def admin_delete_user(user_id: int, db: Session = Depends(get_db), admin=Depends(require_admin)):
    U, C, E = user_models.User, course_models.Course, course_models.Enrollment
    u = db.query(U).filter(U.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    if u.id == admin.id:
        raise HTTPException(status_code=400, detail="You can't delete your own account")
    if u.role == "admin" and _other_active_admins(db, user_id) == 0:
        raise HTTPException(status_code=400, detail="You can't delete the last admin")
    owned = db.query(C).filter(C.instructor_id == user_id).count()
    if owned:
        raise HTTPException(
            status_code=409,
            detail=f"This instructor still owns {owned} course(s). Delete those courses first, or deactivate the account instead.",
        )

    # grades are linked through sections; remove this user's rows explicitly
    db.query(course_models.SectionGrade).filter(course_models.SectionGrade.user_id == user_id).delete(synchronize_session=False)
    db.query(E).filter(E.user_id == user_id).delete(synchronize_session=False)
    db.query(user_models.LoginEvent).filter(user_models.LoginEvent.user_id == user_id).delete(synchronize_session=False)
    db.delete(u)
    db.commit()
    return {"message": f"User {user_id} deleted"}



# Courses

@router.get("/courses")
def list_courses(
    search: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    C, U, E = course_models.Course, user_models.User, course_models.Enrollment
    q = db.query(C, U.full_name).outerjoin(U, U.id == C.instructor_id)
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.filter(or_(C.title.ilike(like), U.full_name.ilike(like)))
    total, rows = _page(q.order_by(C.id.desc()), page, limit)
    counts = {}
    if rows:
        ids = [c.id for c, _ in rows]
        counts = dict(
            db.query(E.course_id, func.count(E.id)).filter(E.course_id.in_(ids)).group_by(E.course_id).all()
        )
    return {
        "total": total,
        "items": [
            {
                "id": c.id,
                "title": c.title,
                "image_url": c.image_url,
                "instructor_id": c.instructor_id,
                "instructor_name": name or "Unknown",
                "sections_count": len(c.sections_data) if c.sections_data else 0,
                "enrolled_count": counts.get(c.id, 0),
            }
            for c, name in rows
        ],
    }


@router.delete("/courses/{course_id}")
def admin_delete_course(course_id: int, db: Session = Depends(get_db), admin=Depends(require_admin)):
    if not db.query(course_models.Course).filter(course_models.Course.id == course_id).first():
        raise HTTPException(status_code=404, detail="Course not found")
    _delete_course_rows(db, course_id)
    db.commit()
    return {"message": f"Course {course_id} deleted"}



# Instructors

@router.get("/instructors")
def list_instructors(
    search: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    U, C = user_models.User, course_models.Course
    q = db.query(U).filter(U.role.in_(STAFF_ROLES))
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.filter(or_(U.full_name.ilike(like), U.username.ilike(like), U.official_title.ilike(like)))
    total, items = _page(q.order_by(U.id.desc()), page, limit)
    counts = {}
    if items:
        counts = dict(
            db.query(C.instructor_id, func.count(C.id))
            .filter(C.instructor_id.in_([u.id for u in items]))
            .group_by(C.instructor_id)
            .all()
        )
    rows = []
    for u in items:
        row = _user_row(u)
        row["courses_count"] = counts.get(u.id, 0)
        rows.append(row)
    return {"total": total, "items": rows}



# Enrollments

@router.get("/enrollments")
def list_enrollments(
    search: str = "",
    user_id: Optional[int] = None,
    course_id: Optional[int] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    E, U, C = course_models.Enrollment, user_models.User, course_models.Course
    q = (
        db.query(E.id, U.id, U.full_name, U.username, C.id, C.title)
        .join(U, U.id == E.user_id)
        .join(C, C.id == E.course_id)
    )
    if user_id:
        q = q.filter(E.user_id == user_id)
    if course_id:
        q = q.filter(E.course_id == course_id)
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.filter(or_(U.full_name.ilike(like), U.username.ilike(like), C.title.ilike(like)))
    total, rows = _page(q.order_by(E.id.desc()), page, limit)
    return {
        "total": total,
        "items": [
            {
                "id": e_id,
                "student_id": uid,
                "student_name": full_name,
                "student_username": username,
                "course_id": cid,
                "course_title": title,
            }
            for e_id, uid, full_name, username, cid, title in rows
        ],
    }


@router.delete("/enrollments/{enrollment_id}")
def admin_delete_enrollment(enrollment_id: int, db: Session = Depends(get_db), admin=Depends(require_admin)):
    E = course_models.Enrollment
    row = db.query(E).filter(E.id == enrollment_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Enrollment not found")
    db.delete(row)
    db.commit()
    return {"message": f"Enrollment {enrollment_id} removed"}