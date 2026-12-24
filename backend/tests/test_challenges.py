"""챌린지·리포트 품질 회귀 테스트.

- 챌린지 우선순위는 '예측 임계경로'(실제 지연 반영) 기준이어야 한다.
- 더 이상 해당되지 않는 열린 챌린지는 만료(expired) 처리한다.
- 일일 리포트는 자동 생성되고, 어제 대비·오늘 마감·예측 임계경로 섹션을 포함한다.
"""
from __future__ import annotations

import tempfile
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Challenge, DailyReport, Project, Task, TaskAssignment, User
from app.seed import seed
from app.services.ai_service import (
    generate_all_daily_reports,
    generate_daily_report,
    generate_user_challenges,
)


@pytest.fixture()
def db():
    path = tempfile.mktemp(suffix=".db")
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    seed(session)
    yield session
    session.close()


def _owner_of(db, task_id: int) -> User | None:
    a = db.query(TaskAssignment).filter_by(task_id=task_id).first()
    return db.get(User, a.user_id) if a else None


def test_challenge_priority_uses_forecast_critical(db, monkeypatch):
    """계획상 비임계여도 예측 기준 임계경로에서 지연되면 CRITICAL 챌린지가 된다.

    시드 데이터의 지연/임계 여부는 날짜·엔진 변경에 따라 달라지므로,
    계획 비임계·예측 임계인 결과를 직접 주입해 규칙만 검증한다.
    """
    from datetime import date as _date

    import app.services.ai_service as svc
    from app.engine.schedule import ScheduleResult, TaskResult

    task = db.get(Task, 21)
    user = _owner_of(db, 21)
    assert user is not None

    planned = _date(2026, 9, 30)
    forecast = _date(2027, 1, 13)
    result = ScheduleResult(
        project_planned_finish=planned,
        project_forecast_finish=forecast,
        expected_delay_days=(forecast - planned).days,
        plan_progress=50.0,
        actual_progress=20.0,
        progress_gap=30.0,
        tasks=[
            TaskResult(
                task_id=21,
                title=task.title,
                schedule_progress=90.0,
                work_progress=20.0,
                effective_progress=20.0,
                plan_end=_date(2026, 8, 31),
                forecast_finish=forecast,
                delay_days=105,
                status="in_progress",
                total_float=5.0,
                is_critical=False,
                forecast_total_float=0.0,
                forecast_is_critical=True,
            )
        ],
    )
    monkeypatch.setattr(svc, "compute_project_schedule", lambda *a, **k: result)

    generate_user_challenges(db, user, today=date.today())
    ch = (
        db.query(Challenge)
        .filter_by(user_id=user.id, task_id=21, status="open")
        .first()
    )
    assert ch is not None
    assert ch.priority == "CRITICAL"
    assert ch.category == "critical_delay"
    assert "예측 임계경로" in ch.message


def test_stale_challenge_expires(db):
    """완료된 태스크의 열린 챌린지는 다음 생성 주기에 만료된다."""
    user = _owner_of(db, 21)
    generate_user_challenges(db, user, today=date.today())
    before = db.query(Challenge).filter_by(user_id=user.id, task_id=21, status="open").count()
    assert before >= 1

    task = db.get(Task, 21)
    task.status = "completed"
    task.actual_end = date.today()
    task.effective_progress = 100.0
    db.flush()

    generate_user_challenges(db, user, today=date.today())
    left = db.query(Challenge).filter_by(user_id=user.id, task_id=21, status="open").count()
    expired = db.query(Challenge).filter_by(user_id=user.id, task_id=21, status="expired").count()
    assert left == 0
    assert expired >= 1


def test_daily_report_has_new_sections_and_auto_generates(db):
    user = db.query(User).filter_by(username="pm_a").one()
    report = generate_daily_report(db, user)
    for section in ("### 어제 대비", "### 오늘 마감", "### 예측 임계경로"):
        assert section in report.content

    # 스케줄러가 부르는 일괄 생성도 동작하고, 같은 날짜는 덮어쓴다.
    n = generate_all_daily_reports(db)
    assert n >= 1
    rows = db.query(DailyReport).filter_by(user_id=user.id, report_date=date.today()).count()
    assert rows == 1


# ---------- AI: mock 가드·숫자 검증 ----------
def test_numbers_preserved_rejects_invented():
    from app.services.ai_service import _numbers_preserved

    facts = "예상 완료 2027-04-16 / 지연 58일 / 진척 36%"
    assert _numbers_preserved(facts, "예상 완료 2027-04-16, 계획보다 58일 지연")
    assert not _numbers_preserved(facts, "예상 완료 2027-05-30, 계획보다 99일 지연")


def test_risk_analysis_mock_never_stores_mock_text(db):
    """mock 프로바이더에서는 [Mock...] 텍스트를 저장하지 않고 결정적 JSON을 만든다."""
    from datetime import date
    from app.models.entities import AIAnalysis
    from app.services.ai_service import analyze_project_risk
    from app.services.schedule_service import compute_project_schedule

    project = db.get(Project, 1)
    analysis = analyze_project_risk(db, project)
    assert analysis.content.startswith("{")
    assert "[Mock" not in analysis.content
    data = __import__("json").loads(analysis.content)
    assert data["basis"] == "deterministic"
    assert data["headline"] and data["situation"]
    assert data["risks"] or data["recommendations"]
    # 근거에 실제 수치가 들어있다 — 오늘 기준 엔진이 계산한 예측 완료일이 그대로 들어가야 한다.
    # (날짜를 하드코딩하면 시간이 지날수록 깨지므로 현재 엔진 결과와 비교한다)
    result = compute_project_schedule(db, project, date.today())
    assert str(result.project_forecast_finish) in analysis.content


def test_risk_analysis_falls_back_when_ai_invents_numbers(db, monkeypatch):
    """AI가 근거에 없는 숫자를 만들면 결정적 브리핑으로 폴백한다."""
    import app.services.ai_service as svc

    class _BadProvider:
        name = "fake"

        def generate(self, prompt, system=None, max_tokens=1500):
            return '{"headline":"예상 완료 2099-12-31, 999일 지연","situation":"없는 숫자"}'

    monkeypatch.setattr(svc, "get_ai_provider", lambda: _BadProvider())
    analysis = svc.analyze_project_risk(db, db.get(Project, 1))
    data = __import__("json").loads(analysis.content)
    assert data["basis"] == "deterministic"
    assert "2099-12-31" not in analysis.content


def test_personalize_exposes_ai_brief(db):
    """검증된 AI 브리핑이 있으면 요약 payload에 ai_brief/ai_watch로 노출된다."""
    import json as _json
    from app.services.ai_service import personalize_risk_summary
    from app.services.schedule_service import compute_project_schedule

    project = db.get(Project, 1)
    result = compute_project_schedule(db, project)
    user = db.query(User).filter_by(username="pm_a").one()
    content = _json.dumps(
        {
            "basis": "ai",
            "headline": "테스트 헤드라인 2027-04-16",
            "situation": "상황",
            "watch_next": "다음 주 확인",
        },
        ensure_ascii=False,
    )
    payload = _json.loads(
        personalize_risk_summary(
            content,
            user=user,
            result=result,
            my_task_ids=set(),
            role_name="Project Manager",
            delayed=[t for t in result.tasks if t.delay_days > 0],
            critical=[t for t in result.tasks if t.forecast_is_critical],
            issues=[],
            user_load=[],
        )
    )
    assert payload["ai_brief"].startswith("테스트 헤드라인")
    assert payload["ai_watch"] == "다음 주 확인"


def test_numbers_preserved_korean_date_forms():
    """한국식 날짜·연도 단독 표기도 근거의 날짜와 같으면 통과해야 한다(오탐 방지)."""
    from app.services.ai_service import _numbers_preserved

    facts = "계획 완료일: 2027-02-17 / 예상 완료일: 2027-08-23 / 예상 지연: 187일"
    assert _numbers_preserved(facts, "2027년 8월 23일 완료 예정, 187일 지연")
    assert _numbers_preserved(facts, "2027년 기준 예상 완료 2027-08-23")
    assert _numbers_preserved(facts, "2027.08.23 완료")
    assert not _numbers_preserved(facts, "2027년 9월 1일 완료 예정")  # 근거에 없는 날짜
    assert not _numbers_preserved(facts, "990일 지연")  # 근거에 없는 숫자


def test_risk_analysis_records_basis_and_reason(db):
    """브리핑 sources에 basis와 사유(reason)를 남긴다(이 테스트 환경은 mock)."""
    import json
    from app.services.ai_service import analyze_project_risk

    project = db.get(Project, 1)
    a = analyze_project_risk(db, project)
    src = json.loads(a.sources)
    assert src["basis"] in ("deterministic", "deterministic-fallback", "ai")
    assert src["reason"] == "mock"


def test_personalize_exposes_ai_meta(db):
    """요약 payload에 AI 생성 근거(basis/reason/generated_at)가 노출된다."""
    import json
    from app.services.ai_service import personalize_risk_summary
    from app.services.schedule_service import compute_project_schedule

    project = db.get(Project, 1)
    result = compute_project_schedule(db, project)
    user = db.query(User).filter_by(username="pm_a").one()
    payload = json.loads(
        personalize_risk_summary(
            None,
            user=user, result=result, my_task_ids=set(), role_name="Project Manager",
            delayed=[], critical=[], issues=[], user_load=[],
            ai_meta={"basis": "deterministic-fallback", "reason": "numbers_mismatch",
                     "generated_at": "2026-12-23T10:00:00", "extra": ["2027"]},
        )
    )
    meta = payload["ai_meta"]
    assert meta["basis"] == "deterministic-fallback"
    assert meta["reason"] == "numbers_mismatch"
    assert meta["extra"] == ["2027"]


def test_project_facts_include_recent_change_risk(db):
    """AI 근거(facts)에 최근 일정 변경의 전/후 예측과 결정적 리스크가 포함된다."""
    import json as _json
    from app.models.entities import ScheduleChange, Task as TaskModel
    from app.services.ai_service import build_project_facts
    from app.services.schedule_service import compute_project_schedule

    project = db.get(Project, 1)
    task = db.get(TaskModel, 21)
    user = _owner_of(db, 21) or db.get(User, 1)
    impact = {
        "forecast_before": "2027-02-17",
        "forecast_after": "2027-02-24",
        "forecast_delta_days": 7,
        "affected_task_ids": [21, 22],
        "risk": {
            "score": 52,
            "level": "HIGH",
            "drivers": [
                {"kind": "finish_slip", "text": "프로젝트 예측 완료 +7일", "value": 7},
                {"kind": "newly_delayed", "text": "신규 지연 2건", "value": 2},
            ],
        },
    }
    db.add(ScheduleChange(
        task_id=task.id,
        before_start=date(2026, 9, 1), after_start=date(2026, 9, 8),
        before_end=date(2026, 9, 10), after_end=date(2026, 9, 17),
        before_workload=40, after_workload=40,
        changed_by=user.id,
        reason="테스트 변경",
        project_impact=_json.dumps(impact, ensure_ascii=False),
    ))
    db.commit()

    result = compute_project_schedule(db, project)
    facts = build_project_facts(project, result, db)
    assert "## 최근 일정 변경" in facts
    assert "예측 완료 2027-02-17→2027-02-24 (7일)" in facts
    assert "리스크 HIGH(52)" in facts
    assert "프로젝트 예측 완료 +7일" in facts
    assert "사유=테스트 변경" in facts


def test_display_forecast_uses_later_of_milestone_and_engine(db):
    """표시 예측 완료일은 마일스톤+지연일과 엔진 예측 중 더 늦은 쪽이다."""
    from datetime import timedelta

    from app.models.entities import Milestone
    from app.services.schedule_service import compute_project_schedule, display_finishes

    project = db.get(Project, 1)
    ms_date = date.today() + timedelta(days=5)
    db.add(Milestone(project_id=project.id, name="오픈(테스트)", sort_order=999, end_date=ms_date))
    db.commit()
    result = compute_project_schedule(db, project)
    planned, forecast = display_finishes(db, project, result)
    expected_planned = max(ms_date, result.project_planned_finish)
    assert planned == expected_planned
    assert forecast >= result.project_forecast_finish
    assert forecast == max(expected_planned + timedelta(days=result.expected_delay_days), result.project_forecast_finish)


def test_forecast_milestones_follow_forecast_curve():
    """예측 마일스톤: 마지막은 예측 완료일, 이전은 계획 진척률에 예측 곡선이 도달하는 날."""
    from types import SimpleNamespace

    from app.api.dashboard import _milestone_forecasts
    from app.engine.schedule import ScheduleResult

    res = ScheduleResult(
        project_planned_finish=date(2026, 9, 30),
        project_forecast_finish=date(2026, 11, 30),
        expected_delay_days=61,
        plan_progress=0,
        actual_progress=0,
        progress_gap=0,
        plan_curve=[(date(2026, 8, 1), 0.0), (date(2026, 9, 15), 50.0), (date(2026, 9, 30), 100.0)],
        forecast_curve=[
            (date(2026, 10, 1), 10.0),
            (date(2026, 10, 20), 50.0),
            (date(2026, 11, 10), 80.0),
            (date(2026, 11, 30), 100.0),
        ],
    )
    ms = [
        SimpleNamespace(id=1, name="개발", end_date=date(2026, 9, 15), progress=0),
        SimpleNamespace(id=2, name="오픈", end_date=date(2026, 9, 30), progress=0),
        SimpleNamespace(id=3, name="완료", end_date=date(2026, 8, 31), progress=100),
    ]
    fm = _milestone_forecasts(ms, res, date(2026, 11, 30))
    assert fm[1] == date(2026, 10, 20)  # 계획 시점 진척 50%에 예측 곡선이 도달하는 날
    assert fm[2] == date(2026, 11, 30)  # 마지막 마일스톤 = 예측 완료일
    assert 3 not in fm  # 완료 마일스톤은 마커 없음


def test_admin_with_only_deleted_memberships_gets_challenges_and_report(db):
    """admin이 삭제된 프로젝트의 멤버십만 가져도 활성 프로젝트 기준으로 챌린지·리포트가 생성된다."""
    from app.models.entities import ProjectMember

    admin = db.query(User).filter_by(username="admin").one()
    ghost = Project(name="삭제된 검증 프로젝트", manager_id=admin.id, is_deleted=True)
    db.add(ghost)
    db.flush()
    db.add(ProjectMember(project_id=ghost.id, user_id=admin.id, role_in_project="manager"))
    db.commit()
    assert admin.memberships  # 멤버십이 비어있지 않지만 전부 삭제된 프로젝트

    generate_user_challenges(db, admin)
    open_ch = db.query(Challenge).filter_by(user_id=admin.id, status="open").all()
    assert open_ch, "삭제된 프로젝트 멤버십만 있어도 활성 프로젝트의 챌린지가 생성돼야 한다"

    rep = generate_daily_report(db, admin)
    assert "볼 프로젝트가 없습니다" not in rep.content
    assert "Project A" in rep.content


def test_pm_daily_report_covers_whole_project(db):
    """PM 일일 리포트는 본인 담당만이 아니라 소속 프로젝트 전체 지연·임계를 담는다."""
    pm = db.query(User).filter_by(username="pm_a").one()
    rep = generate_daily_report(db, pm)
    assert "Project A" in rep.content
    # pm_a 담당이 아닌 태스크가 하나 이상 리포트 본문에 포함돼야 한다(프로젝트 전체 범위)
    owned = {a.task_id for a in db.query(TaskAssignment).filter_by(user_id=pm.id).all()}
    titles = [
        t.title.strip()
        for t in db.query(Task).filter(Task.project_id == 1, Task.is_deleted.is_(False)).all()
        if t.id not in owned and t.title and t.title.strip()
    ]
    assert any(title in rep.content for title in titles), "pm_a 담당이 아닌 프로젝트 태스크가 리포트에 없다"


def test_project_delete_expires_open_challenges(db):
    """프로젝트 삭제 시 해당 프로젝트의 열린 챌린지는 만료된다."""
    from app.services.ai_service import expire_project_challenges

    ch = Challenge(user_id=1, project_id=1, task_id=1, priority="WARNING", category="delay",
                   message="테스트", status="open")
    db.add(ch)
    db.commit()
    n = expire_project_challenges(db, 1)
    db.commit()
    assert n >= 1
    db.refresh(ch)
    assert ch.status == "expired"
