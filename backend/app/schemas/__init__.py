from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Auth / User ----------
class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserBase(BaseModel):
    username: str
    email: str
    name: str


class UserCreate(UserBase):
    password: str
    role_id: int


class UserUpdate(BaseModel):
    email: str | None = None
    name: str | None = None
    password: str | None = None
    role_id: int | None = None
    is_active: bool | None = None
    profile: str | None = None


class UserRead(UserBase, ORMModel):
    id: int
    role_id: int
    is_active: bool
    role_name: str | None = None
    permissions: list[str] = []
    profile: str | None = None
    created_at: datetime


class RoleRead(ORMModel):
    id: int
    name: str
    description: str | None = None
    permissions: list[str] = []


class RoleUpdate(BaseModel):
    description: str | None = None
    permissions: list[str] | None = None


# ---------- Project ----------
class ProjectCreate(BaseModel):
    name: str
    description: str | None = None
    manager_id: int | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    manager_id: int | None = None
    status: str | None = None


class ProjectMemberCreate(BaseModel):
    user_id: int
    role_in_project: str = "member"


class ProjectMemberRead(ORMModel):
    id: int
    project_id: int
    user_id: int
    role_in_project: str
    user_name: str | None = None


class ProjectRead(ORMModel):
    id: int
    name: str
    description: str | None = None
    manager_id: int | None = None
    status: str
    created_at: datetime


class ProjectDetail(ProjectRead):
    members: list[ProjectMemberRead] = []


# ---------- Group ----------
class GroupCreate(BaseModel):
    project_id: int
    name: str
    description: str | None = None
    sort_order: int = 0


class GroupUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    sort_order: int | None = None


class GroupRead(ORMModel):
    id: int
    project_id: int
    name: str
    description: str | None = None
    sort_order: int


# ---------- Task ----------
class TaskCreate(BaseModel):
    project_id: int
    group_id: int | None = None
    parent_id: int | None = None
    title: str
    description: str | None = None
    plan_start: date | None = None
    plan_end: date | None = None
    workload: float = 0
    task_type: str = "normal"
    is_issue: bool = False
    issue_symptom: str | None = None
    issue_cause: str | None = None
    issue_impact: str | None = None
    issue_solution: str | None = None
    issue_resolve_plan_date: date | None = None


class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    group_id: int | None = None
    parent_id: int | None = None
    plan_start: date | None = None
    plan_end: date | None = None
    workload: float | None = None
    status: str | None = None
    task_type: str | None = None
    actual_start: date | None = None
    actual_end: date | None = None
    user_adjustment: float | None = None
    effective_progress: float | None = None
    is_issue: bool | None = None
    issue_symptom: str | None = None
    issue_cause: str | None = None
    issue_impact: str | None = None
    issue_solution: str | None = None
    issue_resolve_plan_date: date | None = None
    issue_resolve_actual_date: date | None = None
    issue_resolve_result: str | None = None
    change_reason: str | None = None
    user_opinion: str | None = None
    # 낙관적 잠금: 프론트가 마지막으로 읽은 revision. 불일치 시 409.
    expected_revision: int | None = None
    sort_order: int | None = None


class TaskReorder(BaseModel):
    """태스크를 같은 부모·그룹 안에서 before_id(앞)/after_id(뒤) 위치로 재배치한다.
    위치 없으면 현재 범위의 맨 뒤에, group_id를 주면 그 그룹(현재 부모 레벨) 맨 뒤로 이동한다."""
    before_id: int | None = None
    after_id: int | None = None
    group_id: int | None = None


class AssignmentCreate(BaseModel):
    user_id: int
    workload_hours: float = 0


class AssignmentRead(ORMModel):
    id: int
    task_id: int
    user_id: int
    workload_hours: float
    user_name: str | None = None


class TaskScheduleState(BaseModel):
    """일정 변경 순간의 태스크 계획값 스냅샷(impact의 before/after 비교용)."""

    plan_start: date | None = None
    plan_end: date | None = None
    workload: float | None = None


class ChangeRiskDriver(BaseModel):
    kind: str
    text: str
    value: int | float | None = None
    task_ids: list[int] = []


class ChangeRiskScenario(BaseModel):
    key: str
    label: str
    finish: date | None = None
    delta_days: int = 0


class ChangeRisk(BaseModel):
    """결정적 변경 리스크(LLM 없이 재현 가능). score 0~100, level LOW/MEDIUM/HIGH."""

    score: int = 0
    level: str = "LOW"
    drivers: list[ChangeRiskDriver] = []
    scenarios: list[ChangeRiskScenario] = []
    history: dict = {}


class ChangeImpact(BaseModel):
    """일정 변경 직후 계산한 영향. 변경 전/후 엔진 결과 비교에서 만든다.

    - forecast_* : 표시 완료일(마지막 마일스톤 기준, 없으면 엔진 값)
    - forecast_delta_days : 달력일 차이(after - before)
    - delay_days_* : 프로젝트 예상 지연일(계획 완료 ↔ 예측 완료)
    - affected_task_ids : 예측 완료 또는 지연일이 달라진 태스크
    - newly_delayed_task_ids : 그중 지연이 새로 발생한 태스크
    - risk : 결정적 변경 리스크 점수·드라이버·what-if 시나리오·이력 통계
    """

    changed_task_id: int
    task_before: TaskScheduleState
    task_after: TaskScheduleState
    planned_before: date | None = None
    planned_after: date | None = None
    forecast_before: date | None = None
    forecast_after: date | None = None
    forecast_delta_days: int = 0
    delay_days_before: int = 0
    delay_days_after: int = 0
    affected_task_ids: list[int] = []
    newly_delayed_task_ids: list[int] = []
    risk: ChangeRisk | None = None


class TaskRead(ORMModel):
    id: int
    project_id: int
    group_id: int | None = None
    parent_id: int | None = None
    title: str
    description: str | None = None
    sort_order: int = 0
    baseline_start: date | None = None
    baseline_end: date | None = None
    baseline_workload: float | None = None
    plan_start: date | None = None
    plan_end: date | None = None
    workload: float
    actual_start: date | None = None
    actual_end: date | None = None
    status: str
    task_type: str
    schedule_progress: float
    work_progress: float
    user_adjustment: float
    effective_progress: float
    is_issue: bool
    created_at: datetime
    updated_at: datetime
    # 사용자 저장마다 1 증가(낙관적 잠금). 엔진 진척 갱신으로는 변하지 않는다.
    revision: int = 1
    assignments: list[AssignmentRead] = []
    children: list["TaskRead"] = []
    group_name: str | None = None
    is_critical: bool = False
    delay_days: int | None = None
    # 예측 기준(실제 지연 반영) 임계 여부/여유
    forecast_is_critical: bool = False
    forecast_total_float: float | None = None
    early_start: date | None = None
    early_finish: date | None = None
    forecast_finish: date | None = None
    total_float: float | None = None
    # 일정 변경 응답에만 채워지는 영향 정보(변경 이력/배너용)
    impact: ChangeImpact | None = None


class TaskDetail(TaskRead):
    group_name: str | None = None
    dependencies: list["DependencyRead"] = []
    delay_days: int | None = None
    is_critical: bool = False


# ---------- Dependency ----------
class DependencyCreate(BaseModel):
    predecessor_id: int
    successor_id: int
    dependency_type: str = "FS"
    lag_days: int = 0


class DependencyRead(ORMModel):
    id: int
    predecessor_id: int
    successor_id: int
    dependency_type: str
    lag_days: int


# ---------- Milestone ----------
class MilestoneCreate(BaseModel):
    project_id: int
    name: str
    description: str | None = None
    sort_order: int = 0
    start_date: date | None = None
    end_date: date | None = None
    owner_id: int | None = None


class MilestoneUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    sort_order: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    progress: float | None = None
    status: str | None = None
    owner_id: int | None = None


class MilestoneRead(ORMModel):
    id: int
    project_id: int
    name: str
    description: str | None = None
    sort_order: int
    start_date: date | None = None
    end_date: date | None = None
    progress: float
    status: str
    owner_id: int | None = None


# ---------- Calendar ----------
class ProjectCalendarEntryCreate(BaseModel):
    date: date
    is_workday: bool = True
    kind: str = "normal"
    hours: float | None = None
    note: str | None = None


class ProjectCalendarUpdate(BaseModel):
    daily_work_hours: float | None = None
    work_days: str | None = None


class ProjectCalendarEntryRead(ORMModel):
    id: int
    date: date
    is_workday: bool
    kind: str
    hours: float | None = None
    note: str | None = None


class UserCalendarEntryCreate(BaseModel):
    date: date
    is_available: bool = True
    kind: str = "normal"
    available_hours: float | None = None
    note: str | None = None


class UserCalendarEntryRead(ORMModel):
    id: int
    date: date
    is_available: bool
    kind: str
    available_hours: float | None = None
    note: str | None = None


# ---------- Progress ----------
class ProgressUpdateCreate(BaseModel):
    current_status: str | None = None
    work_done: str | None = None
    problems: str | None = None
    delay_cause: str | None = None
    delay_cause_category: str | None = None
    response_plan: str | None = None
    next_plan: str | None = None
    extra_opinion: str | None = None
    expected_delay_days: int | None = None
    recovery_plan: str | None = None
    recovery_expected_date: date | None = None


class ProgressUpdateRead(ORMModel):
    id: int
    task_id: int
    author_id: int
    author_name: str | None = None
    current_status: str | None = None
    work_done: str | None = None
    problems: str | None = None
    delay_cause: str | None = None
    delay_cause_category: str | None = None
    response_plan: str | None = None
    next_plan: str | None = None
    extra_opinion: str | None = None
    expected_delay_days: int | None = None
    recovery_plan: str | None = None
    recovery_expected_date: date | None = None
    created_at: datetime


# ---------- Collaboration (편집 중 표시) ----------
class PresenceUpdate(BaseModel):
    """하트비트. task_id가 있으면 "그 태스크를 편집 중", 없으면 "프로젝트를 보고 있음"."""

    task_id: int | None = None


class PresenceRead(BaseModel):
    user_id: int
    user_name: str | None = None
    task_id: int | None = None
    updated_at: datetime
    # 요청한 사용자 본인 여부(프론트에서 "다른 사람"만 표시하기 위함)
    is_self: bool = False


class ScheduleChangeRead(ORMModel):
    id: int
    task_id: int
    before_start: date | None = None
    before_end: date | None = None
    after_start: date | None = None
    after_end: date | None = None
    before_workload: float | None = None
    after_workload: float | None = None
    changed_by: int
    changed_by_name: str | None = None
    changed_at: datetime
    reason: str | None = None
    user_opinion: str | None = None
    project_impact: str | None = None
    # 캐시된 변경 리스크 AI 해설(없으면 null — POST .../risk-comment 로 생성)
    risk_comment: str | None = None
    risk_comment_basis: str | None = None


class ChangeCommentRead(BaseModel):
    """변경 1건의 리스크 해설 응답."""

    change_id: int
    basis: str
    reason: str | None = None
    comment: str


# ---------- Schedule / Analysis ----------
class CriticalPathItem(BaseModel):
    task_id: int
    title: str
    total_float: float
    free_float: float
    early_start: date | None = None
    early_finish: date | None = None
    late_start: date | None = None
    late_finish: date | None = None
    is_critical: bool = False
    # 예측 기준(실제 지연 반영) 지표
    forecast_finish: date | None = None
    forecast_total_float: float = 0.0
    forecast_is_critical: bool = False


class ScheduleAnalysis(BaseModel):
    plan_progress: float
    actual_progress: float
    progress_gap: float
    planned_finish: date | None = None
    forecast_finish: date | None = None
    schedule_delay_days: int | None = None
    critical_path: list[CriticalPathItem] = []
    # 실제 지연이 반영된 임계경로 (계획 기준 critical_path 와 다를 수 있다)
    forecast_critical_path: list[CriticalPathItem] = []


class ChallengeRead(ORMModel):
    id: int
    user_id: int
    project_id: int
    task_id: int | None = None
    priority: str
    category: str
    message: str
    status: str
    created_at: datetime


class ChallengeResponseCreate(BaseModel):
    response: str


class ChallengeResponseRead(ORMModel):
    id: int
    challenge_id: int
    user_id: int
    response: str
    created_at: datetime


class ForecastCreate(BaseModel):
    forecast_finish: date | None = None
    expected_delay_days: int | None = None
    basis: str | None = None
    data_used: str | None = None


class ForecastRead(ORMModel):
    id: int
    project_id: int
    forecast_finish: date | None = None
    expected_delay_days: int | None = None
    basis: str | None = None
    data_used: str | None = None
    actual_finish: date | None = None
    created_at: datetime


class NotificationRead(ORMModel):
    id: int
    user_id: int
    channel: str
    type: str
    title: str
    body: str
    link: str | None = None
    is_read: bool
    is_hidden: bool = False
    created_at: datetime


class AuditLogRead(ORMModel):
    id: int
    actor_id: int | None = None
    action: str
    entity: str
    entity_id: int | None = None
    http_method: str | None = None
    endpoint: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    result: int | None = None
    before: str | None = None
    after: str | None = None
    timestamp: datetime
    reason: str | None = None


TaskDetail.model_rebuild()
TaskRead.model_rebuild()