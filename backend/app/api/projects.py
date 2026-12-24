from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.permissions import (
    SYSTEM_ADMIN,
    audit,
    get_project_or_403,
    require_perm,
)
from app.core.security import get_current_user
from app.models.entities import (
    Group,
    Project,
    ProjectCalendar,
    ProjectMember,
    User,
)
from app.schemas import (
    ProjectCreate,
    ProjectDetail,
    ProjectMemberCreate,
    ProjectMemberRead,
    ProjectRead,
    ProjectUpdate,
)

router = APIRouter(prefix="/projects", tags=["projects"])


def _project_read(p: Project, user: User, db: Session) -> ProjectRead:
    return ProjectRead.model_validate(p)


@router.get("", response_model=list[ProjectRead])
def list_projects(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = db.query(Project).filter(Project.is_deleted.is_(False))
    role_name = user.role.name if user.role else ""
    if role_name != SYSTEM_ADMIN:
        # 일반 사용자/PM: 자신이 참여한 프로젝트만
        member_ids = db.query(ProjectMember.project_id).filter(ProjectMember.user_id == user.id)
        query = query.filter((Project.id.in_(member_ids)) | (Project.manager_id == user.id))
    projects = query.order_by(Project.id).all()
    return [_project_read(p, user, db) for p in projects]


@router.post("", response_model=ProjectRead)
def create_project(
    body: ProjectCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_perm(db, user, "project.create")
    project = Project(name=body.name, description=body.description, manager_id=body.manager_id or user.id)
    db.add(project)
    db.flush()
    db.add(ProjectCalendar(project_id=project.id, daily_work_hours=8.0, work_days="0,1,2,3,4"))
    db.add(ProjectMember(project_id=project.id, user_id=project.manager_id or user.id, role_in_project="manager"))
    audit(db, user.id, "create", "Project", project.id, reason="프로젝트 생성")
    db.commit()
    db.refresh(project)
    return project


@router.post("/restore", response_model=ProjectRead)
def restore_project(
    body: dict,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    require_perm(db, user, "project.create")
    from app.services.project_backup import import_project

    try:
        project = import_project(db, body, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit(db, user.id, "restore", "Project", project.id, reason="프로젝트 복원")
    db.commit()
    db.refresh(project)
    return project


@router.post("/restore-file", response_model=ProjectRead)
async def restore_project_file(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    import json

    require_perm(db, user, "project.create")
    raw = await file.read()
    try:
        body = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="JSON 파일을 읽을 수 없습니다.") from exc
    return restore_project(body, db, user)


@router.get("/{project_id}/backup")
def backup_project(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = get_project_or_403(db, project_id, user)
    require_perm(db, user, "project.edit", project)
    from app.services.project_backup import export_project

    return export_project(db, project)


@router.get("/{project_id}", response_model=ProjectDetail)
def get_project(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = get_project_or_403(db, project_id, user)
    detail = ProjectDetail.model_validate(project)
    detail.members = [
        ProjectMemberRead(
            id=m.id,
            project_id=m.project_id,
            user_id=m.user_id,
            role_in_project=m.role_in_project,
            user_name=m.user.name if m.user else None,
        )
        for m in db.query(ProjectMember).filter_by(project_id=project.id).options(joinedload(ProjectMember.user)).all()
    ]
    return detail


@router.put("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: int,
    body: ProjectUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    project = get_project_or_403(db, project_id, user)
    require_perm(db, user, "project.edit", project)
    before = project.name
    if body.name is not None:
        project.name = body.name
    if body.description is not None:
        project.description = body.description
    if body.manager_id is not None:
        project.manager_id = body.manager_id
    if body.status is not None:
        project.status = body.status
    audit(db, user.id, "update", "Project", project.id, before=before, after=project.name)
    db.commit()
    db.refresh(project)
    return project


def _regenerate_today_reports(db: Session, user_ids: set[int]) -> None:
    """삭제된 프로젝트 내용이 오늘 일일 리포트에 남지 않도록 영향 사용자 리포트를 재생성한다."""
    try:
        from datetime import date

        from app.services.ai_service import generate_daily_report

        for uid in sorted(user_ids):
            u = db.get(User, uid)
            if u is not None and u.is_active:
                generate_daily_report(db, u, date.today())
    except Exception:
        db.rollback()


def _affected_report_users(db: Session, project_id: int) -> set[int]:
    from app.models.entities import Role

    ids = {m.user_id for m in db.query(ProjectMember).filter_by(project_id=project_id).all()}
    admin_role = db.query(Role).filter_by(name="System Administrator").first()
    if admin_role is not None:
        ids |= {u.id for u in db.query(User).filter(User.role_id == admin_role.id, User.is_active.is_(True)).all()}
    return ids


@router.delete("/{project_id}")
def delete_project(
    project_id: int,
    hard: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """프로젝트 삭제. 기본은 soft delete(숨김, 데이터 보존).

    hard=true(시스템 관리자 전용)면 프로젝트와 연관 데이터(태스크·이력·예측·챌린지·리포트 등)를
    DB에서 완전히 삭제한다. 감사 로그는 남긴다.
    """
    project = get_project_or_403(db, project_id, user)
    require_perm(db, user, "project.delete", project)
    from app.services.ai_service import expire_project_challenges

    affected = _affected_report_users(db, project.id)

    if hard:
        role_name = user.role.name if user.role else ""
        if role_name != "System Administrator":
            raise HTTPException(status_code=403, detail="완전 삭제는 시스템 관리자만 할 수 있습니다.")
        from app.services.project_purge import purge_project

        counts = purge_project(db, project.id)
        audit(db, user.id, "delete", "Project", project_id, reason="프로젝트 삭제(hard: DB에서 완전 삭제)")
        db.commit()
        _regenerate_today_reports(db, affected)
        return {"message": "deleted", "hard": True, "purged": counts}

    # 기본: soft delete — 데이터 보존, 조회·집계·챌린지에서 제외
    project.is_deleted = True
    expire_project_challenges(db, project.id)
    audit(db, user.id, "delete", "Project", project.id, reason="프로젝트 삭제(soft)")
    db.commit()
    _regenerate_today_reports(db, affected)
    return {"message": "deleted", "hard": False}


# ---------- Members ----------
@router.get("/{project_id}/members", response_model=list[ProjectMemberRead])
def list_members(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = get_project_or_403(db, project_id, user)
    return [
        ProjectMemberRead(
            id=m.id, project_id=m.project_id, user_id=m.user_id, role_in_project=m.role_in_project,
            user_name=m.user.name if m.user else None,
        )
        for m in db.query(ProjectMember).filter_by(project_id=project.id).options(joinedload(ProjectMember.user)).all()
    ]


@router.post("/{project_id}/members", response_model=ProjectMemberRead)
def add_member(
    project_id: int,
    body: ProjectMemberCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    project = get_project_or_403(db, project_id, user)
    require_perm(db, user, "project.manage_members", project)
    member = db.query(ProjectMember).filter_by(project_id=project.id, user_id=body.user_id).first()
    if member:
        member.role_in_project = body.role_in_project
    else:
        member = ProjectMember(project_id=project.id, user_id=body.user_id, role_in_project=body.role_in_project)
        db.add(member)
    audit(db, user.id, "add_member", "ProjectMember", member.id, after=f"user={body.user_id}")
    db.commit()
    db.refresh(member)
    return ProjectMemberRead(
        id=member.id, project_id=member.project_id, user_id=member.user_id,
        role_in_project=member.role_in_project,
        user_name=db.get(User, member.user_id).name if db.get(User, member.user_id) else None,
    )


@router.delete("/{project_id}/members/{user_id}")
def remove_member(project_id: int, user_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = get_project_or_403(db, project_id, user)
    require_perm(db, user, "project.manage_members", project)
    member = db.query(ProjectMember).filter_by(project_id=project.id, user_id=user_id).first()
    if member:
        audit(db, user.id, "remove_member", "ProjectMember", member.id, reason=f"remove user={user_id}")
        db.delete(member)
        db.commit()
    return {"message": "removed"}