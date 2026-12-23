import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, http } from '../api/client'
import type { ChangeImpact, ChangeRisk, Group, ProgressUpdate, ScheduleChange, Task } from '../api/types'
import { useCan } from '../auth/AuthContext'
import { TaskFormModal } from '../components/TaskFormModal'
import { IconArrowLeft, IconClock, IconFlag, IconHistory, IconLink, IconUser } from '../components/icons'
import { CriticalBadge, DelayMark, InfoTip, ProgressBar, StatusBadge } from '../components/ui'
import { SkeletonCard, SkeletonRow, SkeletonText } from '../components/Skeleton'
import { saveChangeImpact } from '../lib/changeImpact'
import { PresenceBar } from '../components/PresenceBar'
import { othersOf, usePresence } from '../lib/presence'

const CardHead = ({
  icon,
  title,
  hint,
  extra,
  className = 'mb-4',
}: {
  icon?: ReactNode
  title: string
  hint: string
  extra?: ReactNode
  className?: string
}) => (
  <>
    <div className={`flex items-center gap-2 ${className}`}>
      {icon}
      <h3 className="text-sm font-semibold text-ink-900">{title}</h3>
      {extra}
    </div>
    <InfoTip text={hint} corner />
  </>
)

const MetaItem = ({ label, value }: { label: string; value: string }) => (
  <div className="min-w-0">
    <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wide">{label}</div>
    <div className="text-[13px] font-medium text-ink-900 mt-0.5 truncate" title={value}>
      {value}
    </div>
  </div>
)

function impactRiskOf(c: ScheduleChange): ChangeRisk | null {
  if (!c.project_impact) return null
  try {
    const parsed = JSON.parse(c.project_impact)
    return parsed?.risk ?? null
  } catch {
    return null
  }
}

function HistoryRiskCell({
  risk,
  comment,
  loading,
  onGenerate,
}: {
  risk: ChangeRisk | null
  comment?: { comment: string; basis: string }
  loading: boolean
  onGenerate: () => void
}) {
  const level = risk?.level
  return (
    <div className="min-w-[11rem] max-w-[16rem] space-y-1">
      {risk && (
        <span
          className={`badge ring-1 ${
            level === 'HIGH'
              ? 'bg-red-50 text-red-700 ring-red-200'
              : level === 'MEDIUM'
                ? 'bg-amber-100 text-amber-800 ring-amber-300'
                : 'bg-emerald-50 text-emerald-700 ring-emerald-200'
          }`}
          title={risk.drivers.map((d) => d.text).join(' · ')}
        >
          {level === 'HIGH' ? '위험 높음' : level === 'MEDIUM' ? '주의' : '낮음'} · {risk.score}
        </span>
      )}
      {comment ? (
        <div className="text-xs text-slate-600 leading-relaxed">
          <span className="mr-1 text-[10px] font-semibold text-brand-600">
            {comment.basis === 'ai' ? 'AI' : '결정적'}
          </span>
          {comment.comment}
        </div>
      ) : risk ? (
        <button
          type="button"
          onClick={onGenerate}
          disabled={loading}
          className="text-[11px] font-semibold text-brand-600 hover:text-brand-700 disabled:text-slate-400"
        >
          {loading ? '해설 생성 중...' : 'AI 해설 보기'}
        </button>
      ) : (
        <span className="text-slate-300">—</span>
      )}
    </div>
  )
}

export function TaskDetail() {
  const { id } = useParams()
  const taskId = Number(id)
  const navigate = useNavigate()
  const can = useCan()
  const canEditSchedule = can('task.edit_schedule')
  const canUpdateProgress = can('task.update_progress')

  const [task, setTask] = useState<Task | null>(null)
  const [updates, setUpdates] = useState<ProgressUpdate[]>([])
  const [history, setHistory] = useState<ScheduleChange[]>([])
  const [children, setChildren] = useState<Task[]>([])
  const [error, setError] = useState<string | null>(null)
  const [tab, setTab] = useState<'progress' | 'history'>('progress')

  const [progress, setProgress] = useState(0)
  const [adj, setAdj] = useState(0)
  const [pu, setPu] = useState({ work_done: '', current_status: '', problems: '', delay_cause: '', delay_cause_category: '', recovery_plan: '', next_plan: '', expected_delay_days: 0 })
  const [assignUser, setAssignUser] = useState<number>(0)
  const [assignHours, setAssignHours] = useState(0)
  const [users, setUsers] = useState<{ id: number; name: string }[]>([])
  const [groups, setGroups] = useState<Group[]>([])
  const [members, setMembers] = useState<{ user_id: number; user_name?: string }[]>([])
  const [showAddChild, setShowAddChild] = useState(false)
  const [edit, setEdit] = useState({ plan_start: '', plan_end: '', workload: 0, status: 'not_started', actual_start: '', actual_end: '', reason: '' })
  const [savingEdit, setSavingEdit] = useState(false)
  const [editMsg, setEditMsg] = useState<string | null>(null)
  /** 직전 저장에서 돌아온 일정 변경 영향 (배너) */
  const [impact, setImpact] = useState<ChangeImpact | null>(null)
  // 변경 이력별 리스크 해설(캐시 + 방금 생성한 것)
  const [riskComments, setRiskComments] = useState<Record<number, { comment: string; basis: string }>>({})
  const [commentLoading, setCommentLoading] = useState<number | null>(null)
  // 편집 중 표시 — 이 태스크를 편집 중인 사람들
  const presence = usePresence(task?.project_id ?? -1, { taskId, enabled: !!task })
  const editors = othersOf(presence)

  const load = useCallback(async () => {
    try {
      const t = await http.get<Task>(`/tasks/${taskId}`)
      setTask(t)
      setProgress(t.effective_progress)
      setAdj(t.user_adjustment)
      setEdit({
        plan_start: t.plan_start?.slice(0, 10) || '',
        plan_end: t.plan_end?.slice(0, 10) || '',
        workload: t.workload || 0,
        status: t.status || 'not_started',
        actual_start: t.actual_start?.slice(0, 10) || '',
        actual_end: t.actual_end?.slice(0, 10) || '',
        reason: '',
      })
      setError(null)
      const [up, hist, kids] = await Promise.all([
        http.get<ProgressUpdate[]>(`/tasks/${taskId}/progress`),
        http.get<ScheduleChange[]>(`/tasks/${taskId}/history`),
        http.get<Task[]>(`/tasks?project_id=${t.project_id}&parent_id=${t.id}`),
      ])
      setUpdates(up)
      setHistory(hist)
      setRiskComments((prev) => {
        const next = { ...prev }
        for (const h of hist) {
          if (h.risk_comment && !next[h.id]) {
            next[h.id] = { comment: h.risk_comment, basis: h.risk_comment_basis || 'deterministic' }
          }
        }
        return next
      })
      setChildren(kids)
    } catch (e) {
      setError(e instanceof Error ? e.message : '불러오기 실패')
    }
  }, [taskId])

  useEffect(() => {
    load()
    if (!task) return
    http
      .get<{ user_id: number; user_name?: string }[]>(`/projects/${task.project_id}/members`)
      .then((members) => {
        setMembers(members)
        setUsers(members.map((m) => ({ id: m.user_id, name: m.user_name || `#${m.user_id}` })))
      })
      .catch(() => {})
    http
      .get<Group[]>(`/groups/project/${task.project_id}`)
      .then(setGroups)
      .catch(() => {})
  }, [load, taskId, task?.project_id])

  const loadRiskComment = async (change: ScheduleChange) => {
    if (!task) return
    setCommentLoading(change.id)
    try {
      const res = await http.post<{ comment: string; basis: string }>(
        `/tasks/${task.id}/history/${change.id}/risk-comment`,
      )
      setRiskComments((prev) => ({ ...prev, [change.id]: { comment: res.comment, basis: res.basis } }))
    } catch (e) {
      setError(e instanceof Error ? e.message : '해설 생성 실패')
    } finally {
      setCommentLoading(null)
    }
  }

  const saveProgress = async () => {
    if (!task) return
    try {
      await http.put(`/tasks/${task.id}`, {
        effective_progress: progress,
        user_adjustment: adj,
        change_reason: '진척률 보정',
        expected_revision: task.revision,
      })
      load()
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        // 다른 사람이 먼저 저장함 → 최신 값으로 다시 불러온다.
        setError(e.message)
        load()
        return
      }
      setError(e instanceof Error ? e.message : '저장 실패')
    }
  }

  const addProgress = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!task) return
    try {
      await http.post(`/tasks/${task.id}/progress`, pu)
      setPu({ work_done: '', current_status: '', problems: '', delay_cause: '', delay_cause_category: '', recovery_plan: '', next_plan: '', expected_delay_days: 0 })
      load()
    } catch (e) {
      setError(e instanceof Error ? e.message : '저장 실패')
    }
  }

  const addAssignment = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!task || !assignUser) return
    try {
      await http.post(`/tasks/${task.id}/assignments`, { user_id: assignUser, workload_hours: assignHours })
      setAssignUser(0)
      setAssignHours(0)
      load()
    } catch (e) {
      setError(e instanceof Error ? e.message : '저장 실패')
    }
  }

  const saveEdit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!task) return
    setSavingEdit(true)
    setEditMsg(null)
    try {
      const saved = await http.put<Task>(`/tasks/${task.id}`, {
        plan_start: edit.plan_start || null,
        plan_end: edit.plan_end || null,
        workload: edit.workload,
        status: edit.status,
        actual_start: edit.actual_start || null,
        actual_end: edit.actual_end || null,
        change_reason: edit.reason || null,
        // 낙관적 잠금: 내가 읽은 리비전과 다르면 서버가 409로 거부한다.
        expected_revision: task.revision,
      })
      setEdit((v) => ({ ...v, reason: '' }))
      setEditMsg('저장되었습니다.')
      if (saved.impact) {
        // 일정 변경이었으면 영향을 배너로 보여주고, 간트/테이블에서도 이어 보이도록 저장한다.
        setImpact(saved.impact)
        saveChangeImpact(task.project_id, task.id, saved.impact)
      } else {
        setImpact(null)
      }
      load()
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        // 다른 사용자가 먼저 저장함 → 덮어쓰지 않고 최신 내용을 다시 불러온다.
        setEditMsg(e.message)
        setImpact(null)
        load()
        return
      }
      setEditMsg(e instanceof Error ? e.message : '저장 실패')
    } finally {
      setSavingEdit(false)
    }
  }

  if (!task) {
    return (
      <div className="max-w-7xl mx-auto space-y-5">
        <div className="space-y-2">
          <SkeletonText w="w-24" />
          <SkeletonText w="w-80" className="h-7" />
        </div>
        <div className="grid lg:grid-cols-2 gap-4">
          <div className="card p-6 space-y-3">
            <SkeletonText w="w-28" />
            {Array.from({ length: 4 }).map((_, i) => <SkeletonRow key={i} />)}
          </div>
          <div className="card p-6 space-y-3">
            <SkeletonText w="w-28" />
            {Array.from({ length: 4 }).map((_, i) => <SkeletonRow key={i} />)}
          </div>
        </div>
        <SkeletonCard className="h-40" />
      </div>
    )
  }

  const delay = task.delay_days && task.delay_days > 0
  const editingThisTask = editors.some((e) => e.task_id === taskId)

  const scheduleRows = [
    { label: 'Baseline', start: task.baseline_start, end: task.baseline_end, w: task.baseline_workload, note: '변경 불가', dot: 'bg-slate-300' },
    { label: 'Current Plan', start: task.plan_start, end: task.plan_end, w: task.workload, note: '', dot: 'bg-brand-500' },
    { label: 'Actual', start: task.actual_start, end: task.actual_end, w: undefined, note: '', dot: 'bg-emerald-500' },
    { label: 'Forecast', start: task.plan_start, end: task.forecast_finish || task.plan_end, w: undefined, note: '예상', dot: 'bg-amber-400' },
  ]

  const progressValues = [
    {
      label: 'Schedule',
      v: task.schedule_progress,
      sub: '일정 기준 자동',
      hint: '계획 시작~종료 작업일 기준으로, 오늘까지 진행됐어야 할 비율입니다. 실제 완료 여부와 무관하게 시간 경과만으로 계산됩니다.',
    },
    {
      label: 'Work',
      v: task.work_progress,
      sub: '작업량 기준',
      hint: '배정된 작업량(시간) 대비 진행한 비율입니다. 하위 태스크가 있으면 자식 작업량을 합산해 계산합니다.',
    },
    {
      label: 'User Adj',
      v: task.user_adjustment,
      sub: '사용자 보정',
      hint: '담당자가 직접 가감한 보정값(%p)입니다. 일정·작업량 자동 계산과 별도로 Effective에 더해집니다.',
    },
    {
      label: 'Effective',
      v: task.effective_progress,
      sub: '최종',
      hint: '화면에 쓰는 최종 진척률입니다. 작업량 진척에 사용자 보정을 반영한 값이며, S-Curve 실제선과 예측에 사용됩니다.',
    },
  ]

  const assigneeNames = task.assignments.map((a) => a.user_name).filter(Boolean).join(', ')

  // 담당자는 마지막 한 명까지 삭제 가능하되, 마지막 남은 담당자는 삭제 불가
  const deleteAssignment = async (a: { user_id: number; user_name?: string }) => {
    if (!task || task.assignments.length <= 1) return
    try {
      await http.del(`/tasks/${task.id}/assignments/${a.user_id}`)
      load()
    } catch (e) {
      setError(e instanceof Error ? e.message : '담당자 삭제 실패')
    }
  }

  const goBack = () => {
    if (window.history.length > 1) navigate(-1)
    else navigate(`/projects/${task.project_id}`)
  }

  return (
    <div className="max-w-7xl mx-auto space-y-6 animate-fade-in pb-16">
      {error && <div className="card p-4 text-sm text-red-600">{error}</div>}

      {/* 편집 중 표시 — 같은 태스크를 편집 중이면 앰버로 강조 */}
      <PresenceBar entries={editors} projectId={task.project_id} focusTaskId={taskId} />

      {/* 헤더 요약 카드 */}
      <div className="card overflow-hidden">
        <div className="px-6 py-5">
          <button
            onClick={goBack}
            className="inline-flex items-center gap-1.5 text-[13px] text-slate-400 hover:text-ink-700 transition-colors"
          >
            <IconArrowLeft size={14} /> 뒤로가기
          </button>
          <div className="flex items-start justify-between flex-wrap gap-4 mt-2">
            <div className="flex items-center gap-2.5 flex-wrap">
              <h1 className="text-xl font-bold text-ink-900 flex items-center gap-2">
                {task.is_issue && <span className="text-amber-500">⚠️</span>}
                {task.title}
              </h1>
              <StatusBadge status={task.status} />
              {task.is_critical && <CriticalBadge />}
              <DelayMark days={delay ? task.delay_days : 0} />
              <span className="text-xs text-slate-300">#{task.id}</span>
            </div>
            {(canEditSchedule || canUpdateProgress) && (
              <a href="#edit" className="btn-primary !py-2">일정·상태 편집</a>
            )}
          </div>
          <div className="mt-5 pt-5 border-t border-slate-100 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-4">
            <MetaItem label="그룹" value={task.group_name || '-'} />
            <MetaItem label="담당자" value={assigneeNames || '없음'} />
            <MetaItem
              label="계획 기간"
              value={task.plan_start && task.plan_end ? `${task.plan_start.slice(5)} ~ ${task.plan_end.slice(5)}` : '-'}
            />
            <MetaItem label="작업량" value={`${task.workload ? Math.round(task.workload) : 0}h`} />
            <MetaItem label="예상 완료" value={task.forecast_finish?.slice(0, 10) || task.plan_end?.slice(0, 10) || '-'} />
          </div>
        </div>
        <InfoTip
          corner
          text="이 태스크의 상태·일정·작업량 요약입니다. 크리티컬 패스면 프로젝트 완료일에 영향을 주고, 지연일은 예측 종료가 계획보다 늦은 일수입니다."
        />
      </div>

      {/* 진척률 스탯 스트립 */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {progressValues.map(({ label, v, sub, hint }) => (
          <div key={label} className="card px-4 py-3.5">
            <div className="flex items-baseline justify-between gap-2">
              <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wide">{label}</div>
              <span className="text-lg font-bold text-ink-900 tabular-nums leading-none">{Math.round(v)}%</span>
            </div>
            <div className="mt-2 h-1.5 rounded-full bg-slate-100 overflow-hidden">
              <div
                className={`h-full rounded-full transition-all ${label === 'Effective' ? 'bg-ink-900' : label === 'Schedule' ? 'bg-brand-500' : 'bg-slate-400'}`}
                style={{ width: `${Math.min(100, Math.max(0, v))}%` }}
              />
            </div>
            <div className="text-[11px] text-slate-400 mt-1.5 pr-6">{sub}</div>
            <InfoTip text={hint} corner />
          </div>
        ))}
      </div>

      {/* 메인 그리드 */}
      <div className="grid xl:grid-cols-3 gap-6 items-start">
        {/* 좌측: 일정/편집/진척/기록 */}
        <div className="xl:col-span-2 space-y-6 min-w-0">
          <div className="grid lg:grid-cols-2 gap-6 items-stretch">
            {/* 일정 비교 */}
            <div className="card px-4 py-3">
              <CardHead
                className="mb-2"
                icon={<IconClock size={14} className="text-slate-400" />}
                title="일정 비교"
                hint="Baseline은 최초 확정 일정(여기서 바꿀 수 없음), Current Plan은 지금 계획, Actual은 실제 착수·종료, Forecast는 현재 진척으로 예상한 종료일입니다."
              />
              <div>
                {scheduleRows.map((r) => (
                  <div key={r.label} className="flex items-center gap-2.5 py-1.5 px-1 rounded-md hover:bg-surface-50 transition-colors">
                    <span className={`w-2 h-2 rounded-full shrink-0 ${r.dot}`} />
                    <span className="text-[13px] text-slate-500 w-[7.5rem] shrink-0">{r.label}</span>
                    <span className="text-[13px] font-medium text-ink-900 w-[7.5rem] shrink-0 tabular-nums">
                      {r.start ? `${r.start.slice(5)} ~ ${r.end?.slice(5) ?? '-'}` : '—'}
                    </span>
                    <span className="text-[13px] text-slate-500 w-10 shrink-0 tabular-nums">
                      {r.w != null ? `${Math.round(r.w)}h` : ''}
                    </span>
                    {r.note ? <span className="text-[11px] text-slate-400">{r.note}</span> : null}
                  </div>
                ))}
              </div>
            </div>

            {/* 일정·상태 편집 */}
            {(canEditSchedule || canUpdateProgress) ? (
              <div id="edit" className={`card p-5 transition-shadow ${editingThisTask ? 'ring-2 ring-amber-300' : ''}`}>
                <CardHead
                  icon={<IconClock size={15} className="text-slate-400" />}
                  title="일정·상태 편집"
                  hint="계획일·실제일·작업량·상태를 수정합니다. 저장하면 변경 이력에 남습니다. 일정 편집과 진척 입력 권한에 따라 수정 가능한 항목이 다릅니다."
                  extra={<span className="text-[11px] text-slate-400">변경 이력에 기록됩니다</span>}
                />
                <form onSubmit={saveEdit} className="grid grid-cols-2 gap-3 items-end">
                  <div>
                    <label className="label">계획 시작일</label>
                    <input type="date" className="input" value={edit.plan_start} disabled={!canEditSchedule} onChange={(e) => setEdit({ ...edit, plan_start: e.target.value })} />
                  </div>
                  <div>
                    <label className="label">계획 종료일</label>
                    <input type="date" className="input" value={edit.plan_end} disabled={!canEditSchedule} onChange={(e) => setEdit({ ...edit, plan_end: e.target.value })} />
                  </div>
                  <div>
                    <label className="label">실제 시작일</label>
                    <input type="date" className="input" value={edit.actual_start} disabled={!canUpdateProgress} onChange={(e) => setEdit({ ...edit, actual_start: e.target.value })} />
                  </div>
                  <div>
                    <label className="label">실제 종료일</label>
                    <input type="date" className="input" value={edit.actual_end} disabled={!canUpdateProgress} onChange={(e) => setEdit({ ...edit, actual_end: e.target.value })} />
                  </div>
                  <div>
                    <label className="label">작업량 (h)</label>
                    <input type="number" min={0} className="input" value={edit.workload || ''} disabled={!canUpdateProgress} onChange={(e) => setEdit({ ...edit, workload: Number(e.target.value) })} />
                  </div>
                  <div>
                    <label className="label">상태</label>
                    <select className="input" value={edit.status} disabled={!canUpdateProgress} onChange={(e) => setEdit({ ...edit, status: e.target.value })}>
                      {['not_started', 'in_progress', 'delayed', 'blocked', 'completed'].map((s) => (
                        <option key={s} value={s}>{s}</option>
                      ))}
                    </select>
                  </div>
                  <div className="col-span-2">
                    <label className="label">변경 사유</label>
                    <input className="input" value={edit.reason} onChange={(e) => setEdit({ ...edit, reason: e.target.value })} placeholder="예: 요구사항 변경으로 일정 연장" />
                  </div>
                  <div className="col-span-2 flex items-center gap-2">
                    <button type="submit" className="btn-primary" disabled={savingEdit}>{savingEdit ? '저장 중...' : '저장'}</button>
                    {editMsg && <span className={`text-xs ${editMsg === '저장되었습니다.' ? 'text-emerald-600' : 'text-red-600'}`}>{editMsg}</span>}
                  </div>
                </form>

                {/* 변경 직후 영향 배너 (우선순위 ①) */}
                {impact && (
                  <div className="mt-3 rounded-xl bg-amber-50 ring-1 ring-amber-200 px-4 py-3">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 text-[13px] text-amber-900">
                        <div className="flex items-center gap-2 flex-wrap font-semibold">
                          이 변경이 전체 일정에 미친 영향
                          {impact.risk && (
                            <span
                              className={`badge ring-1 ${
                                impact.risk.level === 'HIGH'
                                  ? 'bg-red-50 text-red-700 ring-red-200'
                                  : impact.risk.level === 'MEDIUM'
                                    ? 'bg-amber-100 text-amber-800 ring-amber-300'
                                    : 'bg-emerald-50 text-emerald-700 ring-emerald-200'
                              }`}
                              title={`결정적 리스크 점수 ${impact.risk.score}/100`}
                            >
                              {impact.risk.level === 'HIGH'
                                ? '위험 높음'
                                : impact.risk.level === 'MEDIUM'
                                  ? '주의'
                                  : '낮음'}{' '}
                              · {impact.risk.score}
                            </span>
                          )}
                        </div>
                        <div className="mt-1 font-medium tabular-nums">
                          프로젝트 예측 완료 {impact.forecast_before?.slice(5) ?? '-'} → {impact.forecast_after?.slice(5) ?? '-'}
                          {impact.forecast_delta_days !== 0 &&
                            ` (${impact.forecast_delta_days > 0 ? '+' : ''}${impact.forecast_delta_days}일)`}
                        </div>
                        <div className="text-xs text-amber-700">
                          예상 지연 {impact.delay_days_before}일 → {impact.delay_days_after}일 · 영향 태스크 {impact.affected_task_ids.length}건
                          {impact.newly_delayed_task_ids.length > 0 && ` · 신규 지연 ${impact.newly_delayed_task_ids.length}건`}
                        </div>
                        <div className="mt-0.5 text-xs text-amber-700">
                          이 태스크: 종료 {impact.task_before.plan_end?.slice(5) ?? '-'} → {impact.task_after.plan_end?.slice(5) ?? '-'} ·
                          작업량 {Math.round(impact.task_before.workload ?? 0)}h → {Math.round(impact.task_after.workload ?? 0)}h
                        </div>
                        {impact.risk && impact.risk.drivers.length > 0 && (
                          <div className="mt-1 text-xs text-amber-800">
                            근거: {impact.risk.drivers.map((d) => d.text).join(' · ')}
                          </div>
                        )}
                        {impact.risk && impact.risk.scenarios.length > 0 && (
                          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                            <span className="text-[11px] font-semibold text-amber-700">가정</span>
                            {impact.risk.scenarios.map((s) => (
                              <span
                                key={s.key}
                                className="badge bg-card text-amber-800 ring-1 ring-amber-200 tabular-nums"
                                title={`시나리오 후 예측 완료일 ${s.finish ?? '-'} (현재 대비 +${s.delta_days}일)`}
                              >
                                {s.label} {s.finish?.slice(5) ?? '-'}
                                {s.key !== 'base' && s.delta_days > 0 ? ` (+${s.delta_days}일)` : ''}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <Link
                          to={`/projects/${task.project_id}/schedule`}
                          className="text-xs font-semibold text-amber-700 hover:text-amber-900 hover:underline"
                        >
                          간트에서 보기
                        </Link>
                        <button
                          onClick={() => setImpact(null)}
                          className="text-amber-500 hover:text-amber-800 font-bold leading-none"
                          title="닫기"
                        >
                          ×
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            ) : null}
          </div>

          {/* 진척률 보정 */}
          <div className="card p-6">
            <div className="flex items-center justify-between mb-3">
              <CardHead
                className="mb-0"
                icon={<IconFlag size={15} className="text-slate-400" />}
                title="진척률 보정"
                hint="최종 진척(Effective)과 사용자 보정(User Adjustment)을 직접 입력합니다. 일정 엔진이 계산한 Schedule 진척과 다를 수 있으며, 저장 즉시 예측·S-Curve에 반영됩니다."
              />
              <span className="text-lg font-bold text-ink-900 tabular-nums">{Math.round(task.effective_progress)}%</span>
            </div>
            <ProgressBar value={task.effective_progress} />
            <div className="mt-4 flex items-end gap-3 flex-wrap">
              <div className="w-36">
                <label className="label">진척률 보정</label>
                <input type="number" className="input" value={progress} onChange={(e) => setProgress(Number(e.target.value))} />
              </div>
              <div className="w-36">
                <label className="label">User Adjustment</label>
                <input type="number" className="input" value={adj} onChange={(e) => setAdj(Number(e.target.value))} />
              </div>
              {canUpdateProgress && (
                <button className="btn-primary" onClick={saveProgress}>
                  저장
                </button>
              )}
            </div>
          </div>

          {/* 탭: 진행 기록 / 변경 이력 */}
          <div className="flex gap-1 border-b border-slate-200">
            {([
              ['progress', `진행 기록 (${updates.length})`, IconClock],
              ['history', `변경 이력 (${history.length})`, IconHistory],
            ] as const).map(([key, label, Icon]) => (
              <button
                key={key}
                onClick={() => setTab(key)}
                className={`flex items-center gap-1.5 px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-colors ${
                  tab === key ? 'border-brand-600 text-brand-600' : 'border-transparent text-slate-400 hover:text-slate-600'
                }`}
              >
                <Icon size={14} />
                {label}
              </button>
            ))}
          </div>

          {tab === 'progress' && (
            <div className="grid lg:grid-cols-2 gap-6">
              <div className="card p-6">
                <CardHead
                  title="진행 기록 입력"
                  hint="수행 내용·현재 상황·문제·지연 원인·대책을 남깁니다. 지연 원인과 예상 추가 일수는 예측 지연과 리스크 요약에 반영됩니다."
                />
                {canUpdateProgress ? (
                <form onSubmit={addProgress} className="space-y-3">
                  <div>
                    <label className="label">수행 내용</label>
                    <input className="input" value={pu.work_done} onChange={(e) => setPu({ ...pu, work_done: e.target.value })} />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="label">현재 상황</label>
                      <input className="input" value={pu.current_status} onChange={(e) => setPu({ ...pu, current_status: e.target.value })} />
                    </div>
                    <div>
                      <label className="label">문제점</label>
                      <input className="input" value={pu.problems} onChange={(e) => setPu({ ...pu, problems: e.target.value })} />
                    </div>
                  </div>
                  <div>
                    <label className="label">지연 원인 카테고리</label>
                    <select className="input" value={pu.delay_cause_category} onChange={(e) => setPu({ ...pu, delay_cause_category: e.target.value })}>
                      <option value="">선택</option>
                      {['요구사항 변경', '설계 변경', '기술 문제', 'Issue 발생', '선행 Task 지연', '외부 업체 지연', '인력 부족', '사용자 휴가/부재', '작업량 증가', '환경 문제', '기타'].map((c) => (
                        <option key={c} value={c}>{c}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="label">지연 원인</label>
                    <input className="input" value={pu.delay_cause} onChange={(e) => setPu({ ...pu, delay_cause: e.target.value })} />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="label">대응/대책</label>
                      <input className="input" value={pu.recovery_plan} onChange={(e) => setPu({ ...pu, recovery_plan: e.target.value })} />
                    </div>
                    <div>
                      <label className="label">예상 추가 일수</label>
                      <input type="number" className="input" value={pu.expected_delay_days || ''} onChange={(e) => setPu({ ...pu, expected_delay_days: Number(e.target.value) })} />
                    </div>
                  </div>
                  <div>
                    <label className="label">다음 계획</label>
                    <input className="input" value={pu.next_plan} onChange={(e) => setPu({ ...pu, next_plan: e.target.value })} />
                  </div>
                  <button className="btn-primary w-full justify-center">저장</button>
                </form>
                ) : null}
              </div>

              <div className="space-y-3">
                {updates.length === 0 ? (
                  <div className="card p-10 text-center text-sm text-slate-400">아직 진행 기록이 없습니다</div>
                ) : (
                  updates.map((u) => (
                    <div key={u.id} className="card p-4">
                      <div className="flex items-center justify-between text-xs text-slate-400 mb-2">
                        <span className="font-medium text-slate-500">{u.author_name}</span>
                        <span>{u.created_at?.slice(0, 16).replace('T', ' ')}</span>
                      </div>
                      {u.current_status && <div className="text-sm text-ink-700 mt-1">📌 {u.current_status}</div>}
                      {u.work_done && <div className="text-sm text-slate-600 mt-1">✅ {u.work_done}</div>}
                      {u.problems && <div className="text-sm text-slate-600 mt-1">⚠️ {u.problems}</div>}
                      {u.delay_cause && (
                        <div className="mt-2 text-xs">
                          <span className="badge bg-red-50 text-red-500 ring-1 ring-red-200">{u.delay_cause_category || '지연'}</span>
                          <span className="ml-2 text-slate-600">{u.delay_cause}</span>
                        </div>
                      )}
                      {u.recovery_plan && (
                        <div className="text-xs text-slate-600 mt-1">
                          대책: {u.recovery_plan}
                          {u.expected_delay_days != null && ` (${u.expected_delay_days}일)`}
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>
          )}

          {tab === 'history' && (
            <div className="card overflow-hidden">
              <div className="px-6 py-4 border-b border-slate-100">
                <CardHead
                  className="mb-0"
                  title="일정 변경 이력"
                  hint="계획 시작·종료일이나 작업량이 바뀔 때마다 자동 기록됩니다. 변경 전·후 값과 사유를 확인할 수 있습니다."
                />
              </div>
              {history.length === 0 ? (
                <div className="p-10 text-center text-sm text-slate-400">변경 이력 없음</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-surface-50">
                      <tr className="border-b border-slate-200">
                        <th className="th">변경일</th>
                        <th className="th">변경자</th>
                        <th className="th">시작일 변경</th>
                        <th className="th">종료일 변경</th>
                        <th className="th">작업량 변경</th>
                        <th className="th">리스크 · AI 해설</th>
                        <th className="th">사유</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {history.map((c) => (
                        <tr key={c.id}>
                          <td className="td whitespace-nowrap text-xs text-slate-500">{c.changed_at?.slice(0, 16).replace('T', ' ')}</td>
                          <td className="td">{c.changed_by_name}</td>
                          <td className="td">
                            <span className="text-slate-400">{c.before_start?.slice(5) ?? '-'}</span>
                            <span className="mx-1.5 text-slate-300">→</span>
                            <span className="font-medium">{c.after_start?.slice(5) ?? '-'}</span>
                          </td>
                          <td className="td">
                            <span className="text-slate-400">{c.before_end?.slice(5) ?? '-'}</span>
                            <span className="mx-1.5 text-slate-300">→</span>
                            <span className="font-medium">{c.after_end?.slice(5) ?? '-'}</span>
                          </td>
                          <td className="td">
                            {c.before_workload != null ? `${c.before_workload}h` : '-'} → {c.after_workload != null ? `${c.after_workload}h` : '-'}
                          </td>
                          <td className="td">
                            <HistoryRiskCell
                              risk={impactRiskOf(c)}
                              comment={riskComments[c.id]}
                              loading={commentLoading === c.id}
                              onGenerate={() => loadRiskComment(c)}
                            />
                          </td>
                          <td className="td text-xs text-slate-500">{c.reason || c.user_opinion || '-'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>

        {/* 우측: 담당자 / 하위 Task */}
        <div className="xl:col-span-1 space-y-6 min-w-0">
          <div className="card p-6">
            <CardHead
              icon={<IconUser size={15} className="text-slate-400" />}
              title="담당자"
              hint="이 태스크에 배정된 사람과 배정 시간입니다. 여러 명을 넣을 수 있고, 마지막 한 명은 삭제할 수 없습니다."
            />
            {task.assignments.length === 0 ? (
              <div className="text-sm text-slate-400 py-2">담당자 없음</div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {task.assignments.map((a) => (
                  <span key={a.id} className="group/assign relative inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-surface-50 ring-1 ring-slate-200 text-sm">
                    <span className="w-5 h-5 rounded-full bg-brand-100 text-brand-600 grid place-items-center text-[10px] font-bold">
                      {(a.user_name || '?').slice(0, 1)}
                    </span>
                    {a.user_name || `#${a.user_id}`}
                    <span className="text-xs text-slate-400">{a.workload_hours}h</span>
                    {can('task.assign') && task.assignments.length > 1 && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation()
                          deleteAssignment(a)
                        }}
                        className="absolute -top-1.5 -right-1.5 w-5 h-5 rounded-full bg-red-500 text-white grid place-items-center shadow opacity-0 group-hover/assign:opacity-100 transition-opacity hover:bg-red-600"
                        title="담당자 삭제"
                        aria-label={`${a.user_name || a.user_id} 담당자 삭제`}
                      >
                        <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round">
                          <path d="M18 6 6 18M6 6l12 12" />
                        </svg>
                      </button>
                    )}
                  </span>
                ))}
              </div>
            )}
            {can('task.assign') ? (
            <form onSubmit={addAssignment} className="mt-4 flex gap-2">
              <select className="input flex-1" value={assignUser} onChange={(e) => setAssignUser(Number(e.target.value))}>
                <option value={0}>사용자 선택</option>
                {users.map((u) => (
                  <option key={u.id} value={u.id}>{u.name}</option>
                ))}
              </select>
              <input type="number" className="input w-20" placeholder="h" value={assignHours || ''} onChange={(e) => setAssignHours(Number(e.target.value))} />
              <button className="btn-secondary">추가</button>
            </form>
            ) : null}
          </div>

          <div className="card p-6">
            <div className="flex items-center justify-between mb-4">
              <CardHead
                className="mb-0"
                icon={<IconLink size={15} className="text-slate-400" />}
                title="하위 Task"
                hint="이 태스크 아래의 자식 작업입니다. 부모 진척은 자식 작업량을 합산해 계산됩니다. 항목을 누르면 해당 상세로 이동합니다."
              />
              {can('task.create') && (
              <button onClick={() => setShowAddChild(true)} className="btn-secondary !py-1.5 !px-3 text-xs">
                + 하위 Task 추가
              </button>
              )}
            </div>
            {(task.children || children).length === 0 ? (
              <div className="text-sm text-slate-400 py-2">하위 Task 없음</div>
            ) : (
              <div className="space-y-1">
                {(task.children || children).map((c) => (
                  <button key={c.id} onClick={() => navigate(`/tasks/${c.id}`)} className="w-full flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl hover:bg-surface-50 transition-colors">
                    <span className="text-[13px] text-ink-700 flex items-center gap-2">
                      {c.is_issue && <span className="text-amber-500">⚠️</span>}
                      {c.title}
                    </span>
                    <span className="text-xs font-semibold text-slate-500">{Math.round(c.effective_progress)}%</span>
                  </button>
                ))}
              </div>
            )}
            {task.description && (
              <div className="mt-4 pt-4 border-t border-slate-100">
                <div className="label">설명</div>
                <div className="text-sm text-slate-600 whitespace-pre-wrap">{task.description}</div>
              </div>
            )}
          </div>
        </div>
      </div>

      <TaskFormModal
        open={showAddChild}
        projectId={task.project_id}
        groups={groups}
        members={members}
        defaultParentId={task.id}
        onClose={() => setShowAddChild(false)}
        onSaved={load}
      />
    </div>
  )
}