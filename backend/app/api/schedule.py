from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_project_or_403, require_perm
from app.core.ratelimit import rate_limit
from app.core.security import get_current_user
from app.models.entities import Project, User
from app.schemas import (
    CriticalPathItem,
    ForecastCreate,
    ForecastRead,
    ScheduleAnalysis,
)
from app.services.ai_service import analyze_project_risk, create_forecast
from app.services.schedule_service import compute_project_schedule

router = APIRouter(prefix="/projects/{project_id}", tags=["schedule"])


def _compute_or_conflict(db: Session, project_id: int):
    from fastapi import HTTPException

    try:
        return compute_project_schedule(db, db.get(Project, project_id))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=f"일정 계산 충돌: {exc}") from exc


@router.get("/schedule-analysis", response_model=ScheduleAnalysis)
def schedule_analysis(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = get_project_or_403(db, project_id, user)
    result = _compute_or_conflict(db, project_id)
    return ScheduleAnalysis(
        plan_progress=result.plan_progress,
        actual_progress=result.actual_progress,
        progress_gap=result.progress_gap,
        planned_finish=result.project_planned_finish,
        forecast_finish=result.project_forecast_finish,
        schedule_delay_days=result.expected_delay_days,
        critical_path=[
            CriticalPathItem(
                task_id=t.task_id, title=t.title, total_float=t.total_float, free_float=t.free_float,
                early_start=t.early_start, early_finish=t.early_finish,
                late_start=t.late_start, late_finish=t.late_finish, is_critical=t.is_critical,
                forecast_finish=t.forecast_finish,
                forecast_total_float=t.forecast_total_float,
                forecast_is_critical=t.forecast_is_critical,
            )
            for t in result.tasks
        ],
        forecast_critical_path=[
            CriticalPathItem(
                task_id=t.task_id, title=t.title, total_float=t.total_float, free_float=t.free_float,
                early_start=t.early_start, early_finish=t.early_finish,
                late_start=t.late_start, late_finish=t.late_finish, is_critical=t.is_critical,
                forecast_finish=t.forecast_finish,
                forecast_total_float=t.forecast_total_float,
                forecast_is_critical=t.forecast_is_critical,
            )
            for t in result.tasks
            if t.forecast_is_critical
        ],
    )


@router.get("/critical-path", response_model=list[CriticalPathItem])
def critical_path(
    project_id: int,
    basis: str = "plan",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """basis=plan(계획 기준) | forecast(실제 지연 반영)."""
    project = get_project_or_403(db, project_id, user)
    result = _compute_or_conflict(db, project_id)
    if basis == "forecast":
        items = [t for t in result.tasks if t.forecast_is_critical]
        items.sort(key=lambda t: (t.early_start or date.max, t.forecast_finish or date.max, t.task_id))
    else:
        items = [t for t in result.tasks if t.is_critical]
        items.sort(key=lambda t: (t.early_start or date.max, t.early_finish or date.max, t.task_id))
    return [
        CriticalPathItem(
            task_id=t.task_id, title=t.title, total_float=t.total_float, free_float=t.free_float,
            early_start=t.early_start, early_finish=t.early_finish,
            late_start=t.late_start, late_finish=t.late_finish, is_critical=t.is_critical,
            forecast_finish=t.forecast_finish,
            forecast_total_float=t.forecast_total_float,
            forecast_is_critical=t.forecast_is_critical,
        )
        for t in items
    ]


@router.get("/forecast", response_model=list[ForecastRead])
def list_forecasts(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = get_project_or_403(db, project_id, user)
    from app.models.entities import Forecast

    return db.query(Forecast).filter_by(project_id=project.id).order_by(Forecast.created_at).all()


@router.post("/forecast", response_model=ForecastRead)
def make_forecast(project_id: int, body: ForecastCreate | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = get_project_or_403(db, project_id, user)
    require_perm(db, user, "forecast.manage", project)
    forecast = create_forecast(db, project)
    if body:
        if body.forecast_finish:
            forecast.forecast_finish = body.forecast_finish
        if body.expected_delay_days is not None:
            forecast.expected_delay_days = body.expected_delay_days
        if body.basis:
            forecast.basis = body.basis
        db.commit()
        db.refresh(forecast)
    return forecast


@router.post("/ai-risk-analysis", dependencies=[Depends(rate_limit(5, 300, "ai"))])
def risk_analysis(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    project = get_project_or_403(db, project_id, user)
    _compute_or_conflict(db, project_id)  # 충돌 시 409
    analysis = analyze_project_risk(db, project)
    return {"id": analysis.id, "type": analysis.analysis_type, "content": analysis.content}

@router.get("/forecast-accuracy")
def forecast_accuracy(project_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """예측 정확도 추적: 예측 스냅샷 추이, 실제 완료 대비 오차(MAE·편향), 변경 리스크 적중률.

    - actual_finish: 모든 잎 태스크가 완료(actual_end 있음)일 때만 확정된다.
    - 리스크 적중: 변경 시점의 예측(forecast_after)보다 이후(현재) 예측이 더 늦어졌는지.
    """
    import json

    from app.models.entities import Forecast, ScheduleChange, Task
    from app.services.schedule_service import display_finishes

    project = get_project_or_403(db, project_id, user)
    result = compute_project_schedule(db, project)
    planned_finish, forecast_finish = display_finishes(db, project, result)

    tasks = db.query(Task).filter_by(project_id=project.id, is_deleted=False).all()
    parent_ids = {t.parent_id for t in tasks if t.parent_id}
    leaves = [t for t in tasks if t.id not in parent_ids]
    actual_finish = None
    if leaves and all(t.status == "completed" and t.actual_end for t in leaves):
        actual_finish = max(t.actual_end for t in leaves)

    forecasts = (
        db.query(Forecast)
        .filter_by(project_id=project.id)
        .order_by(Forecast.created_at, Forecast.id)
        .all()
    )
    snapshots = [
        {
            "created_at": f.created_at.isoformat() if f.created_at else None,
            "forecast_finish": f.forecast_finish.isoformat() if f.forecast_finish else None,
            "expected_delay_days": f.expected_delay_days,
            "basis": f.basis,
        }
        for f in forecasts
    ]
    mae_days = bias_days = None
    if actual_finish is not None:
        errs = [(f.forecast_finish - actual_finish).days for f in forecasts if f.forecast_finish]
        if errs:
            mae_days = round(sum(abs(e) for e in errs) / len(errs), 1)
            bias_days = round(sum(errs) / len(errs), 1)  # +면 예측이 실제보다 늦게(비관적)

    first_finish = forecasts[0].forecast_finish if forecasts else None
    shift_days = (
        (forecast_finish - first_finish).days
        if first_finish is not None and forecast_finish is not None
        else None
    )

    changes = (
        db.query(ScheduleChange)
        .join(Task, ScheduleChange.task_id == Task.id)
        .filter(Task.project_id == project.id)
        .order_by(ScheduleChange.changed_at.desc())
        .limit(20)
        .all()
    )
    by_level: dict[str, dict[str, int]] = {}
    items = []
    for c in changes:
        if not c.project_impact:
            continue
        try:
            impact = json.loads(c.project_impact)
        except (ValueError, TypeError):
            continue
        risk = impact.get("risk")
        if not risk:
            continue
        fa_raw = impact.get("forecast_after")
        fa = date.fromisoformat(fa_raw) if isinstance(fa_raw, str) else None
        slip = (forecast_finish - fa).days if (forecast_finish and fa) else None
        worsened = bool(slip is not None and slip > 0)
        level = risk.get("level") or "LOW"
        bucket = by_level.setdefault(level, {"total": 0, "worsened": 0})
        bucket["total"] += 1
        if worsened:
            bucket["worsened"] += 1
        items.append({
            "change_id": c.id,
            "task_id": c.task_id,
            "changed_at": c.changed_at.isoformat() if c.changed_at else None,
            "level": level,
            "score": risk.get("score"),
            "forecast_after": fa_raw,
            "later_slip_days": slip,
            "worsened": worsened,
        })

    return {
        "project_id": project.id,
        "planned_finish": planned_finish.isoformat() if planned_finish else None,
        "current_forecast_finish": forecast_finish.isoformat() if forecast_finish else None,
        "first_forecast_finish": first_finish.isoformat() if first_finish else None,
        "forecast_shift_days": shift_days,
        "forecast_count": len(snapshots),
        "snapshots": snapshots,
        "actual_finish": actual_finish.isoformat() if actual_finish else None,
        "mae_days": mae_days,
        "bias_days": bias_days,
        "risk_changes": {
            "total": sum(b["total"] for b in by_level.values()),
            "by_level": by_level,
            "items": items,
        },
    }
