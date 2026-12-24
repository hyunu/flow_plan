"""프로젝트 삭제 시 연관 데이터를 모두 제거(purge)한다.

soft delete만 하면 멤버십·태스크·챌린지·예측·리포트 등이 남아
권한/챌린지/리포트 계산에 잔재가 생긴다(실제로 삭제된 프로젝트 멤버십만 남아
관리자 챌린지·리포트가 비는 문제가 있었다). 감사 로그(audit_logs)만 기록으로 남긴다.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.entities import (
    AIAnalysis,
    Baseline,
    Challenge,
    ChallengeResponse,
    EditPresence,
    Forecast,
    Group,
    Milestone,
    Notification,
    Project,
    ProjectCalendar,
    ProjectCalendarEntry,
    ProjectMember,
    ProgressSnapshot,
    ProgressUpdate,
    ScheduleChange,
    Task,
    TaskAssignment,
    TaskDependency,
    WeeklyReport,
)


def purge_project(db: Session, project_id: int) -> dict:
    """프로젝트와 연관된 모든 데이터를 삭제한다(커밋은 호출자)."""
    task_ids = [r[0] for r in db.query(Task.id).filter_by(project_id=project_id).all()]
    challenge_ids = [r[0] for r in db.query(Challenge.id).filter_by(project_id=project_id).all()]
    calendar_ids = [r[0] for r in db.query(ProjectCalendar.id).filter_by(project_id=project_id).all()]

    counts: dict[str, int] = {}

    def _del(name: str, query) -> None:
        n = query.delete(synchronize_session=False)
        if n:
            counts[name] = counts.get(name, 0) + n

    if challenge_ids:
        _del("challenge_responses", db.query(ChallengeResponse).filter(ChallengeResponse.challenge_id.in_(challenge_ids)))
    _del("challenges", db.query(Challenge).filter_by(project_id=project_id))

    if task_ids:
        links = [f"/tasks/{tid}" for tid in task_ids] + [f"/projects/{project_id}", f"/projects/{project_id}/schedule"]
        _del("notifications", db.query(Notification).filter(Notification.link.in_(links)))
        _del("progress_updates", db.query(ProgressUpdate).filter(ProgressUpdate.task_id.in_(task_ids)))
        _del("schedule_changes", db.query(ScheduleChange).filter(ScheduleChange.task_id.in_(task_ids)))
        _del("task_assignments", db.query(TaskAssignment).filter(TaskAssignment.task_id.in_(task_ids)))
        _del(
            "task_dependencies",
            db.query(TaskDependency).filter(
                (TaskDependency.predecessor_id.in_(task_ids)) | (TaskDependency.successor_id.in_(task_ids))
            ),
        )
    _del("tasks", db.query(Task).filter_by(project_id=project_id))
    _del("groups", db.query(Group).filter_by(project_id=project_id))
    _del("milestones", db.query(Milestone).filter_by(project_id=project_id))
    if calendar_ids:
        _del(
            "project_calendar_entries",
            db.query(ProjectCalendarEntry).filter(ProjectCalendarEntry.calendar_id.in_(calendar_ids)),
        )
    _del("project_calendars", db.query(ProjectCalendar).filter_by(project_id=project_id))
    _del("progress_snapshots", db.query(ProgressSnapshot).filter_by(project_id=project_id))
    _del("baselines", db.query(Baseline).filter_by(project_id=project_id))
    _del("forecasts", db.query(Forecast).filter_by(project_id=project_id))
    _del("weekly_reports", db.query(WeeklyReport).filter_by(project_id=project_id))
    _del("ai_analyses", db.query(AIAnalysis).filter_by(project_id=project_id))
    _del("edit_presence", db.query(EditPresence).filter_by(project_id=project_id))
    _del("project_members", db.query(ProjectMember).filter_by(project_id=project_id))

    db.query(Project).filter_by(id=project_id).delete(synchronize_session=False)
    counts["projects"] = 1
    return counts


def purge_deleted_projects(db: Session) -> list[dict]:
    """이미 soft delete된 프로젝트들의 잔여 데이터를 일괄 정리한다(일회성 마이그레이션용)."""
    out: list[dict] = []
    ids = [r[0] for r in db.query(Project.id).filter(Project.is_deleted.is_(True)).all()]
    for pid in ids:
        out.append({"project_id": pid, "purged": purge_project(db, pid)})
    db.commit()
    return out
