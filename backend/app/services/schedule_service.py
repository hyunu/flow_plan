"""Schedule Service: DB 모델 ↔ Deterministic Engine 연결."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.engine.calendar import (
    ProjectCalendarSpec,
    UserCalendarSpec,
    WorkingCalendar,
    work_days_from_str,
)
from app.engine.schedule import (
    EngineTaskInput,
    ScheduleResult,
    run_schedule_engine,
)
from app.models.entities import (
    Forecast,
    Milestone,
    Project,
    ProjectCalendar,
    ProjectCalendarEntry,
    ScheduleChange,
    Task,
    TaskDependency,
    User,
    UserCalendar,
    UserCalendarEntry,
)


def _project_calendar_spec(project: Project) -> ProjectCalendarSpec:
    cal: ProjectCalendar | None = project.calendar
    exceptions: dict[date, float] = {}
    if cal:
        for entry in cal.entries:
            if not entry.is_workday:
                exceptions[entry.date] = 0.0
            elif entry.hours is not None:
                exceptions[entry.date] = entry.hours
        work_days = work_days_from_str(cal.work_days)
        daily = cal.daily_work_hours
    else:
        work_days = {0, 1, 2, 3, 4}
        daily = 8.0
    return ProjectCalendarSpec(work_days=work_days, daily_work_hours=daily, exceptions=exceptions)


def _user_calendar_spec(db: Session, user_id: int) -> UserCalendarSpec | None:
    cal = db.query(UserCalendar).filter_by(user_id=user_id).first()
    if not cal:
        return None
    exceptions: dict[date, float] = {}
    for entry in cal.entries:
        if not entry.is_available:
            exceptions[entry.date] = 0.0
        elif entry.available_hours is not None:
            exceptions[entry.date] = entry.available_hours
    return UserCalendarSpec(daily_work_hours=cal.daily_work_hours, exceptions=exceptions)


def parent_aggregates(tasks: list[Task]) -> dict[int, tuple[float | None, date | None, date | None]]:
    """Child Task를 기반으로 Parent Task의 (진척률, 계획 시작, 계획 종료)를 **계산만** 한다.

    DB 엔티티를 변이하지 않는다 — 조회 중 계산이 저장으로 새는 것을 막기 위해
    엔진 입력을 만들 때는 이 결과를 덮어쓴다. (시드처럼 실제로 반영해야 하는
    곳은 `_aggregate_parents` 를 쓴다)
    """
    by_parent: dict[int, list[Task]] = {}
    for t in tasks:
        if t.parent_id:
            by_parent.setdefault(t.parent_id, []).append(t)

    out: dict[int, tuple[float | None, date | None, date | None]] = {}
    for parent in tasks:
        children = by_parent.get(parent.id)
        if not children:
            continue
        # 작업량 가중 평균 진척률
        total_w = sum(max(c.workload, 1.0) for c in children)
        agg_progress = sum(c.effective_progress * max(c.workload, 1.0) for c in children) / total_w if total_w else 0
        progress = None
        if not parent.progress_is_manual:
            progress = round(min(100.0, max(0.0, agg_progress)), 1)
        plan_starts = [c.plan_start for c in children if c.plan_start]
        plan_ends = [c.plan_end for c in children if c.plan_end]
        out[parent.id] = (
            progress,
            min(plan_starts) if plan_starts else None,
            max(plan_ends) if plan_ends else None,
        )
        # 부모 workload는 시드의 원래 값을 유지한다. 자식 합(병렬 모듈을 순차로 취급)으로 덮어쓰면
        # 예측 일정(forecast)이 비현실적으로 늘어난다.
    return out


def _aggregate_parents(tasks: list[Task]) -> None:
    """parent_aggregates 결과를 엔티티에 반영한다(시드 등 저장이 목적인 경우)."""
    for parent_id, (progress, start, end) in parent_aggregates(tasks).items():
        parent = next((t for t in tasks if t.id == parent_id), None)
        if parent is None:
            continue
        if progress is not None:
            parent.effective_progress = progress
        if start is not None:
            parent.plan_start = start
        if end is not None:
            parent.plan_end = end


def _engine_inputs(
    db: Session, project: Project
) -> tuple[list[EngineTaskInput], list[tuple[int, int, str, int]], WorkingCalendar, dict[int, UserCalendarSpec]]:
    """DB 상태를 엔진 입력으로 변환한다. (시뮬레이션도 같은 입력을 재사용한다)"""
    tasks = db.query(Task).filter_by(project_id=project.id, is_deleted=False).all()
    deps = db.query(TaskDependency).join(Task, TaskDependency.successor_id == Task.id).filter(
        Task.project_id == project.id
    ).all()

    # 조회 중 엔티티를 변이하지 않는다(계산 결과만 입력에 덮어쓴다).
    aggregates = parent_aggregates(tasks)

    project_cal = WorkingCalendar(_project_calendar_spec(project))

    # 사용자 캘린더 결합: 엔진은 작업량 기반 forecast 시 프로젝트 캘린더를 주로 사용.
    user_cals: dict[int, UserCalendarSpec] = {}
    assigned_ids = {a.user_id for t in tasks for a in t.assignments}
    for uid in assigned_ids:
        spec = _user_calendar_spec(db, uid)
        if spec:
            user_cals[uid] = spec

    inputs: list[EngineTaskInput] = []
    for t in tasks:
        progress = t.effective_progress
        plan_start = t.plan_start
        plan_end = t.plan_end
        derived = aggregates.get(t.id)
        if derived is not None:
            agg_progress, agg_start, agg_end = derived
            if agg_progress is not None:
                progress = agg_progress
            if agg_start is not None:
                plan_start = agg_start
            if agg_end is not None:
                plan_end = agg_end
        inputs.append(
            EngineTaskInput(
                id=t.id,
                title=t.title,
                plan_start=plan_start,
                plan_end=plan_end,
                workload=t.workload,
                effective_progress=progress,
                status=t.status,
                assignments=[(a.user_id, a.workload_hours) for a in t.assignments],
                parent_id=t.parent_id,
                actual_end=t.actual_end,
            )
        )

    dep_tuples = [(d.predecessor_id, d.successor_id, d.dependency_type, d.lag_days) for d in deps]
    return inputs, dep_tuples, project_cal, user_cals


def compute_project_schedule(db: Session, project: Project, today: date | None = None) -> ScheduleResult:
    inputs, dep_tuples, project_cal, user_cals = _engine_inputs(db, project)
    return run_schedule_engine(inputs, dep_tuples, project_cal, user_cals, today=today)


def simulate_project_schedule(
    db: Session,
    project: Project,
    overrides: dict[int, dict],
    today: date | None = None,
) -> ScheduleResult:
    """DB를 바꾸지 않고 일부 태스크 입력만 바꿔 엔진을 다시 돌린다(what-if 시나리오용).

    overrides: {task_id: {"workload": ..., "plan_end": ..., ...}} — EngineTaskInput 필드명.
    """
    inputs, dep_tuples, project_cal, user_cals = _engine_inputs(db, project)
    for t in inputs:
        change = overrides.get(t.id)
        if change:
            for key, value in change.items():
                setattr(t, key, value)
    return run_schedule_engine(inputs, dep_tuples, project_cal, user_cals, today=today)


def display_finishes(db: Session, project: Project, result: ScheduleResult) -> tuple[date | None, date | None]:
    """표시용 (계획 완료일, 예측 완료일)을 돌려준다.

    완료일은 "마지막 마일스톤(end_date 있음) + 예상 지연일" 기준으로 통일하고,
    마일스톤이 없으면 엔진 값을 그대로 쓴다. 대시보드와 일정 변경 영향(impact) 배너가
    같은 날짜를 보이도록 하는 단일 출처."""
    milestones = db.query(Milestone).filter_by(project_id=project.id).order_by(Milestone.sort_order).all()
    open_ms = next((m for m in reversed(milestones) if m.end_date), None)
    if open_ms:
        planned = open_ms.end_date
        # 마일스톤(오픈)이 엔진 계획 완료일보다 이르면(시드 데이터 불일치) 더 늦은 엔진 계획을 쓴다.
        # 그래야 표시 계획→예측, 지연일, 계획/예측 곡선·리포트 수치가 서로 일치한다.
        if result.project_planned_finish and result.project_planned_finish > planned:
            planned = result.project_planned_finish
        forecast = planned + timedelta(days=result.expected_delay_days)
        if result.project_forecast_finish and result.project_forecast_finish > forecast:
            forecast = result.project_forecast_finish
        return planned, forecast
    return result.project_planned_finish, result.project_forecast_finish


#: 프로젝트당 유지하는 예측 스냅샷 개수 (대시보드 "이전 예측" 오버레이가 참조하는 최신 1건 포함)
FORECAST_SNAPSHOT_KEEP = 10


def snapshot_forecast(
    db: Session,
    project: Project,
    result: ScheduleResult,
    basis: str = "일정 변경 전 스냅샷",
) -> Forecast:
    """현재 엔진 결과를 예측 스냅샷(Forecast)으로 남긴다.

    `data_used` JSON에 forecast_curve를 함께 저장해 대시보드가
    "이전 예측 vs 지금 예측" 오버레이를 그릴 수 있게 한다. 프로젝트당 최신 N건만 유지한다."""
    curve = [{"date": d.isoformat(), "pct": pct} for d, pct in result.forecast_curve]
    row = Forecast(
        project_id=project.id,
        forecast_finish=result.project_forecast_finish,
        expected_delay_days=result.expected_delay_days,
        basis=basis,
        data_used=json.dumps(
            {
                "planned_finish": str(result.project_planned_finish),
                "forecast_finish": str(result.project_forecast_finish),
                "forecast_curve": curve,
            },
            ensure_ascii=False,
        ),
    )
    db.add(row)
    db.commit()
    # 유지 개수 초과분 정리 (delete()에 offset()을 못 걸므로 대상 id를 먼저 조회)
    stale_ids = [
        r[0]
        for r in db.query(Forecast.id)
        .filter_by(project_id=project.id)
        .order_by(Forecast.created_at.desc(), Forecast.id.desc())
        .offset(FORECAST_SNAPSHOT_KEEP)
        .all()
    ]
    if stale_ids:
        db.query(Forecast).filter(Forecast.id.in_(stale_ids)).delete(synchronize_session=False)
        db.commit()
    return row


def _risk_level(score: int) -> str:
    if score >= 50:
        return "HIGH"
    if score >= 20:
        return "MEDIUM"
    return "LOW"


def build_change_risk(
    before: ScheduleResult,
    after: ScheduleResult,
    affected: list[int],
    newly_delayed: list[int],
    delta: int,
    scenarios: list[dict] | None = None,
    history: dict | None = None,
) -> dict:
    """결정적 변경 리스크(점수·등급·근거 드라이버). LLM 없이 재현 가능하다.

    점수 구성(0~100): 예측 완료 지연(최대 40) + 신규 지연(최대 25)
    + 예측 임계경로 신규 편입(최대 20) + 30일 내 반복 변경(최대 10). 개선은 감점.
    """
    after_by = {t.task_id: t for t in after.tasks}
    before_by = {t.task_id: t for t in before.tasks}
    critical_new = [
        tid
        for tid in affected
        if tid in after_by
        and after_by[tid].forecast_is_critical
        and not (tid in before_by and before_by[tid].forecast_is_critical)
    ]
    drivers: list[dict] = []
    score = 0
    if delta > 0:
        score += min(40, delta * 4)
        drivers.append({"kind": "finish_slip", "text": f"프로젝트 예측 완료 +{delta}일", "value": delta})
    elif delta < 0:
        score -= min(20, abs(delta) * 2)
        drivers.append({"kind": "finish_gain", "text": f"프로젝트 예측 완료 {delta}일(앞당김)", "value": delta})
    if newly_delayed:
        score += min(25, 12 * len(newly_delayed))
        drivers.append({
            "kind": "newly_delayed",
            "text": f"신규 지연 {len(newly_delayed)}건",
            "value": len(newly_delayed),
            "task_ids": newly_delayed[:10],
        })
    if critical_new:
        score += min(20, 10 * len(critical_new))
        drivers.append({
            "kind": "critical_exposure",
            "text": f"예측 임계경로 편입 {len(critical_new)}건",
            "value": len(critical_new),
            "task_ids": critical_new[:10],
        })
    hist = history or {}
    recent = int(hist.get("task_changes") or 0)
    if recent >= 3:
        score += min(10, 3 * recent)
        drivers.append({
            "kind": "frequent_changes",
            "text": f"30일 내 이 태스크 변경 {recent}회",
            "value": recent,
        })
    score = max(0, min(100, int(round(score))))
    return {
        "score": score,
        "level": _risk_level(score),
        "drivers": drivers,
        "scenarios": scenarios or [],
        "history": hist,
    }


CHANGE_HISTORY_DAYS = 30


def change_history_stats(db: Session, project_id: int, task_id: int, days: int = CHANGE_HISTORY_DAYS) -> dict:
    """최근 N일 변경 빈도(결정적 통계). 현재 변경(이미 커밋된 행)도 포함된다."""
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    task_changes = db.query(ScheduleChange).filter(
        ScheduleChange.task_id == task_id, ScheduleChange.changed_at >= since
    ).count()
    project_changes = db.query(ScheduleChange).join(Task, ScheduleChange.task_id == Task.id).filter(
        Task.project_id == project_id, ScheduleChange.changed_at >= since
    ).count()
    return {"days": days, "task_changes": task_changes, "project_changes": project_changes}


def build_change_scenarios(
    db: Session,
    project: Project,
    task: Task,
    after_finishes: tuple[date | None, date | None],
    today: date | None = None,
) -> list[dict]:
    """what-if 3점: 현재 / 변경 태스크에 +3일·+7일(8h/일 기준) 작업이 더 걸리면."""
    base_finish = after_finishes[1]
    scenarios: list[dict] = [{
        "key": "base",
        "label": "현재",
        "finish": base_finish.isoformat() if base_finish else None,
        "delta_days": 0,
    }]
    base_workload = float(task.workload or 0)
    for key, label, extra_days in (("slip3", "+3일 더 걸리면", 3), ("slip7", "+7일 더 걸리면", 7)):
        sim = simulate_project_schedule(
            db, project, {task.id: {"workload": base_workload + 8.0 * extra_days}}, today=today
        )
        finish = display_finishes(db, project, sim)[1]
        delta = (finish - base_finish).days if finish and base_finish else 0
        scenarios.append({
            "key": key,
            "label": label,
            "finish": finish.isoformat() if finish else None,
            "delta_days": delta,
        })
    return scenarios


def build_change_impact(
    before: ScheduleResult,
    after: ScheduleResult,
    before_finishes: tuple[date | None, date | None],
    after_finishes: tuple[date | None, date | None],
    changed_task_id: int,
    task_before: dict,
    task_after: dict,
    scenarios: list[dict] | None = None,
    history: dict | None = None,
) -> dict:
    """변경 전/후 엔진 결과를 비교해 영향 딕셔너리를 만든다(CP-03 계약).

    - affected: 예측 완료(forecast_finish) 또는 지연일(delay_days)이 달라진 태스크
    - newly_delayed: 그중 지연이 새로 발생(0 → 양수)한 태스크
    - risk: 결정적 변경 리스크 점수·드라이버·what-if 시나리오·이력 통계
    """
    b_by = {t.task_id: t for t in before.tasks}
    affected: list[int] = []
    newly_delayed: list[int] = []
    for a in sorted(after.tasks, key=lambda t: t.task_id):
        b = b_by.get(a.task_id)
        if b is None:
            continue
        if a.forecast_finish != b.forecast_finish or a.delay_days != b.delay_days:
            affected.append(a.task_id)
            if b.delay_days <= 0 < a.delay_days:
                newly_delayed.append(a.task_id)

    planned_before, forecast_before = before_finishes
    planned_after, forecast_after = after_finishes
    delta = (
        (forecast_after - forecast_before).days
        if forecast_before is not None and forecast_after is not None
        else 0
    )
    risk = build_change_risk(
        before, after, affected, newly_delayed, delta, scenarios=scenarios, history=history
    )
    return {
        "changed_task_id": changed_task_id,
        "task_before": task_before,
        "task_after": task_after,
        "planned_before": planned_before,
        "planned_after": planned_after,
        "forecast_before": forecast_before,
        "forecast_after": forecast_after,
        "forecast_delta_days": delta,
        "delay_days_before": before.expected_delay_days,
        "delay_days_after": after.expected_delay_days,
        "affected_task_ids": affected,
        "newly_delayed_task_ids": newly_delayed,
        "risk": risk,
    }


def upsert_progress_snapshot(db: Session, project: Project, result: ScheduleResult, today: date | None = None) -> None:
    """오늘 날짜의 계획/실적 진척을 한 줄로 남긴다. 같은 날은 덮어쓴다."""
    from app.models.entities import ProgressSnapshot

    day = today or date.today()
    row = db.query(ProgressSnapshot).filter_by(project_id=project.id, snapshot_date=day).first()
    if row:
        row.actual_progress = result.actual_progress
        row.plan_progress = result.plan_progress
    else:
        db.add(ProgressSnapshot(
            project_id=project.id,
            snapshot_date=day,
            actual_progress=result.actual_progress,
            plan_progress=result.plan_progress,
        ))


def apply_engine_progress(db: Session, project: Project, today: date | None = None) -> ScheduleResult:
    """엔진 계산 결과를 Task의 자동 진척률(schedule_progress)에 반영하고 커밋한다."""
    result = compute_project_schedule(db, project, today)
    by_id = {t.id: t for t in db.query(Task).filter_by(project_id=project.id, is_deleted=False).all()}
    for tr in result.tasks:
        task = by_id.get(tr.task_id)
        if task:
            task.schedule_progress = tr.schedule_progress
            # 엔진의 작업량 기준 진척(완료=100)을 저장. 그 안에 사용자 보정이 포함되어 있어도
            # 별도 저장되는 user_adjustment와 충돌하지 않는다.
            task.work_progress = tr.work_progress
            # 수동 보정(progress_is_manual)이 아니면 effective = 자동 진척률 + 사용자 보정
            if not task.progress_is_manual:
                task.effective_progress = min(100.0, max(0.0, tr.schedule_progress + task.user_adjustment))
    db.commit()
    upsert_progress_snapshot(db, project, result, today)
    db.commit()
    return result