import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { http } from '../api/client'
import type { DashboardData, ForecastAccuracy, Task } from '../api/types'
import {
  IconAlert,
  IconArrowLeft,
  IconCalendar,
  IconClock,
  IconFlag,
  IconLink,
  IconList,
  IconProjects,
  IconSparkles,
  IconUser,
} from '../components/icons'
import { ProgressChart } from '../components/ProgressChart'
import { AISummary } from '../components/AISummary'
import { Skeleton, SkeletonCard, SkeletonCircle, SkeletonRow, SkeletonText } from '../components/Skeleton'
import { Badge, DelayMark, EmptyState, InfoTip, PanelHeader, ProgressBar, StatCard, StatusBadge } from '../components/ui'

function accuracyLevelLabel(level: string): string {
  return level === 'HIGH' ? '위험 높음' : level === 'MEDIUM' ? '주의' : '낮음'
}

function accuracyLevelClass(level: string): string {
  return level === 'HIGH'
    ? 'bg-red-50 text-red-700 ring-red-200'
    : level === 'MEDIUM'
      ? 'bg-amber-100 text-amber-800 ring-amber-300'
      : 'bg-emerald-50 text-emerald-700 ring-emerald-200'
}

/** 예측 완료일 스냅샷 미니 추이 차트(위로 갈수록 예측이 늦어짐). */
function ForecastSpark({ snapshots }: { snapshots: ForecastAccuracy['snapshots'] }) {
  const pts: { ts: number; label: string }[] = []
  for (const sn of snapshots) {
    if (!sn.forecast_finish) continue
    const ts = new Date(sn.forecast_finish + 'T00:00:00').getTime()
    if (Number.isFinite(ts)) pts.push({ ts, label: sn.forecast_finish })
  }
  if (pts.length < 2) return null
  const min = Math.min(...pts.map((p) => p.ts))
  const max = Math.max(...pts.map((p) => p.ts))
  const W = 180
  const H = 34
  const pad = 4
  const x = (i: number) => pad + (i * (W - pad * 2)) / (pts.length - 1)
  const y = (ts: number) => (max === min ? H / 2 : pad + ((max - ts) / (max - min)) * (H - pad * 2))
  return (
    <svg width={W} height={H} className="mt-1 block overflow-visible" role="img" aria-label="예측 완료일 추이">
      <polyline
        fill="none"
        stroke="rgb(var(--brand-500))"
        strokeWidth={1.6}
        points={pts.map((p, i) => `${x(i)},${y(p.ts)}`).join(' ')}
      />
      {pts.map((p, i) => (
        <circle key={i} cx={x(i)} cy={y(p.ts)} r={2.2} fill="rgb(var(--brand-500))">
          <title>{p.label}</title>
        </circle>
      ))}
    </svg>
  )
}

export function Dashboard() {
  const { id } = useParams()
  const projectId = Number(id)
  const navigate = useNavigate()

  const [data, setData] = useState<DashboardData | null>(null)
  const [accuracy, setAccuracy] = useState<ForecastAccuracy | null>(null)
  const [tasks, setTasks] = useState<Task[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = () => {
    setLoading(true)
    Promise.all([
      http.get<DashboardData>(`/dashboard/projects/${projectId}`),
      http.get<Task[]>(`/tasks?project_id=${projectId}&include_children=true`),
      http.get<ForecastAccuracy>(`/projects/${projectId}/forecast-accuracy`),
    ])
      .then(([d, t, acc]) => {
        setData(d)
        setTasks(t)
        setAccuracy(acc)
        setError(null)
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(load, [projectId])

  if (loading) {
    return (
      <div className="max-w-[1400px] mx-auto space-y-5">
        {/* 헤더 */}
        <div className="flex items-center justify-between flex-wrap gap-4">
          <div className="space-y-2">
            <SkeletonText w="w-24" />
            <SkeletonText w="w-72" className="h-7" />
          </div>
          <SkeletonText w="w-40" className="h-10" />
        </div>
        {/* KPI */}
        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-4">
          {Array.from({ length: 5 }).map((_, i) => (
            <SkeletonCard key={i} />
          ))}
        </div>
        {/* AI 요약 */}
        <div className="card p-6">
          <div className="flex items-center gap-2 mb-3">
            <SkeletonCircle size="w-7 h-7" />
            <SkeletonText w="w-32" />
          </div>
          <div className="space-y-2">
            <SkeletonText w="w-full" />
            <SkeletonText w="w-5/6" />
            <SkeletonText w="w-2/3" />
          </div>
        </div>
        {/* 차트 + Milestone */}
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 card p-6">
            <SkeletonText w="w-24" className="mb-4" />
            <Skeleton className="h-52 w-full" />
          </div>
          <div className="card p-6 space-y-4">
            <SkeletonText w="w-28" />
            {Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="space-y-1.5">
                <div className="flex justify-between">
                  <SkeletonText w="w-24" />
                  <SkeletonText w="w-8" />
                </div>
                <Skeleton className="h-2 w-full" />
              </div>
            ))}
          </div>
        </div>
        {/* 3패널 */}
        <div className="grid md:grid-cols-3 gap-4">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="card p-6 space-y-3">
              <SkeletonText w="w-28" />
              {Array.from({ length: 4 }).map((_, j) => (
                <SkeletonRow key={j} />
              ))}
            </div>
          ))}
        </div>
        {/* 하단 2열 */}
        <div className="grid lg:grid-cols-2 gap-4">
          {Array.from({ length: 2 }).map((_, i) => (
            <div key={i} className="card p-6 space-y-3">
              <SkeletonText w="w-32" />
              {Array.from({ length: 3 }).map((_, j) => (
                <SkeletonRow key={j} />
              ))}
            </div>
          ))}
        </div>
      </div>
    )
  }
  if (error) return <div className="card p-6 text-red-600">{error}</div>
  if (!data) return null

  // 진척곡선용 Task 기간 집계
  const agg = (key: 'baseline' | 'plan') => {
    const dates = tasks
      .map((t) => (key === 'baseline' ? [t.baseline_start, t.baseline_end] : [t.plan_start, t.plan_end]))
      .flat()
      .filter((d): d is string => !!d)
      .sort()
    return dates.length ? { start: dates[0], end: dates[dates.length - 1] } : { start: undefined, end: undefined }
  }
  const b = agg('baseline')
  const p = agg('plan')

  const riskChip =
    data.risk_level === 'CRITICAL'
      ? 'bg-red-50 text-red-600 ring-red-200'
      : data.risk_level === 'WARNING'
        ? 'bg-amber-50 text-amber-700 ring-amber-200'
        : 'bg-emerald-50 text-emerald-700 ring-emerald-200'

  return (
    <div className="max-w-[1400px] mx-auto space-y-5 animate-fade-in">
      {/* 헤더 */}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div>
          <Link
            to="/projects"
            className="inline-flex items-center gap-1.5 text-[13px] text-slate-400 hover:text-ink-700 transition-colors"
          >
            <IconArrowLeft size={14} />
            프로젝트
          </Link>
          <div className="flex items-center gap-3 mt-1">
            <h1 className="text-xl font-bold text-ink-900">{data.project_name}</h1>
            <span className={`badge ring-1 ${riskChip}`}>위험도 {data.risk_level}</span>
            <InfoTip text="프로젝트의 전반적 리스크 수준(Safety Signal)입니다. NORMAL(정상) / WARNING(지연 위험) / CRITICAL(심각)으로 구분되며, 지연 Task·예측 초과·이슈 해결 지연 등을 종합해 계산됩니다." />
          </div>
        </div>
        <div className="flex items-center gap-3">
          <Link
            to={`/projects/${projectId}/schedule`}
            className="btn-primary"
          >
            <IconCalendar size={15} />
            전체 일정 보기
          </Link>
        </div>
      </div>

      {/* KPI */}
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-4">
        <StatCard
          label="전체 진척률"
          value={`${data.overall_progress}%`}
          sub="작업량 가중 평균"
          icon={<IconProjects size={15} />}
          tone={data.progress_gap > 0 ? 'warn' : 'ok'}
          delta={{ text: `${Math.abs(data.progress_gap)}%`, dir: data.progress_gap > 0 ? 'down' : 'up' }}
          hint="각 태스크의 실제 진척률(effective progress)을 작업량(workload)으로 가중 평균한 값입니다. 작업량이 큰 태스크가 전체 수치에 더 큰 영향을 줍니다."
        />
        <StatCard
          label="계획 진척률"
          value={`${data.plan_progress}%`}
          sub="일정 기준 자동 계산"
          icon={<IconClock size={15} />}
          hint="계획 일정을 순수하게 시간 경과(작업일)로 페이싱한 기준값입니다. 태스크 실제 완료 여부와 무관하게 계획 구간 안에서 '오늘까지 진행됐어야 할 비율'을 작업량 가중 평균으로 계산하며, 마지막 계획 종료일에 100%가 됩니다."
        />
        <StatCard
          label="Progress Gap"
          value={`${data.progress_gap > 0 ? '-' : '+'}${Math.abs(data.progress_gap)}%`}
          sub={data.progress_gap > 0 ? '계획 대비 지연(-)' : '계획 이상 진행(+)'}
          icon={<IconAlert size={15} />}
          tone={data.progress_gap > 0 ? 'danger' : 'ok'}
          hint="실제 진척률 − 계획 진척률입니다. 음수(−)면 실제가 계획보다 뒤처져 지연 상태, 양수(+)면 계획 이상으로 진행 중인 상태를 뜻합니다."
        />
        <StatCard
          label="지연 Task"
          value={data.delayed_tasks.length}
          sub="자동 감지"
          icon={<IconFlag size={15} />}
          tone={data.delayed_tasks.length > 0 ? 'danger' : 'ok'}
          hint="계획 종료일보다 예측 종료일이 늦어져 지연이 감지된 태스크 수입니다. 클릭하면 지연 태스크 목록(일정 화면)으로 이동합니다."
          to={`/projects/${projectId}/schedule?view=table&filter=delayed`}
        />
        <StatCard
          label="미해결 Issue"
          value={data.issues.length}
          sub="해결 예정일 추적"
          icon={<IconAlert size={15} />}
          tone={data.issues.length > 0 ? 'warn' : 'ok'}
          hint="아직 해결되지 않은 이슈 태스크 수입니다. 해결 예정일이 지나면 리스크로 분류되어 AI 요약과 경고에 반영됩니다."
          to={`/projects/${projectId}/schedule?view=table&filter=unresolved`}
        />
        <StatCard
          label="예상 완료일"
          value={data.forecast_finish?.slice(5) || '-'}
          sub="진척 기반 전망"
          icon={<IconCalendar size={15} />}
          tone={data.expected_delay_days > 0 ? 'warn' : 'ok'}
          hint="현재 진척률과 크리티컬 패스(CPM) 계산을 바탕으로 예측한 프로젝트 완료일입니다. 계획 완료일 대비 지연이 예상되면 예상 지연 일수가 표시됩니다."
        />
        <StatCard
          label="예상 지연"
          value={data.expected_delay_days > 0 ? `+${data.expected_delay_days}일` : '정상'}
          sub={
            (data.critical_delay_days ?? 0) > 0
              ? `임계경로 지연 +${data.critical_delay_days}일`
              : data.expected_delay_days > 0
                ? '계획 대비 지연'
                : '계획 준수'
          }
          icon={<IconClock size={15} />}
          tone={data.expected_delay_days > 0 ? 'danger' : 'ok'}
          hint={`계획 완료일(${data.planned_finish?.slice(5) || '-'}) 대비 예상 완료일이 늦어지는 일수입니다. '임계경로 지연'은 실제 지연을 반영한 예측 임계경로에서 가장 많이 밀린 작업일입니다(5일 이상이면 CRITICAL).`}
        />
      </div>

      {/* 진척곡선 + Milestone */}
      <div className="grid lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2">
          <ProgressChart
            tasks={tasks}
            plannedFinish={data.planned_finish}
            forecastFinish={data.forecast_finish}
            planProgress={data.plan_progress}
            actualProgress={data.overall_progress}
            baselineStart={b.start}
            baselineEnd={b.end}
            planStart={p.start}
            planEnd={p.end}
            expectedDelayDays={data.expected_delay_days}
            milestones={data.milestones}
            planCurve={data.plan_curve}
            forecastCurve={data.forecast_curve}
            prevForecastCurve={data.prev_forecast_curve}
            prevForecastFinish={data.prev_forecast_finish}
            progressSnapshots={data.progress_snapshots}
            onRefresh={load}
          />
        </div>
        <div className="card p-6">
          <PanelHeader
            title="Milestone"
            hint="프로젝트의 중간 목표입니다. 진행률은 일정 화면의 마일스톤 항목에서 직접 관리합니다. 하단의 계획 완료일은 현재 계획 일정(CPM)으로 계산한 완료일이며, 우측 상단 예상 완료는 여기에 예측 지연을 반영한 값입니다."
            action={
              <Link to={`/projects/${projectId}/schedule`} className="text-xs text-brand-600 hover:underline">
                일정 보기
              </Link>
            }
          />
          <div className="space-y-4">
            {data.milestones.map((m) => (
              <Link key={m.id} to={`/projects/${projectId}/schedule`} className="block group">
                <div className="flex items-center justify-between text-[13px] mb-1.5">
                  <span className="text-ink-700 font-medium group-hover:text-brand-600 transition-colors">
                    <span className="text-slate-300 mr-1.5">{m.sort_order}.</span>
                    {m.name}
                  </span>
                  <span className="text-xs font-semibold text-slate-500">{Math.round(m.progress)}%</span>
                </div>
                <ProgressBar value={m.progress} />
              </Link>
            ))}
          </div>
          <div className="mt-5 pt-4 border-t border-slate-100 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-400">계획 완료일</span>
            <span className="text-sm font-bold text-ink-900">{data.planned_finish || '-'}</span>
          </div>
        </div>
      </div>

      {/* 프로젝트 현황 요약 */}
      {data.ai_summary ? (
        <div className="card p-6 bg-gradient-to-br from-surface-100/60 to-card">
          <div className="flex items-center gap-2 mb-3">
            <span className="w-7 h-7 rounded-lg bg-gradient-to-br from-brand-500 to-violet-500 text-white grid place-items-center shadow-sm">
              <IconSparkles size={15} />
            </span>
            <h3 className="text-sm font-semibold text-ink-900">프로젝트 현황 요약</h3>
            <InfoTip
              corner
              text="한두 줄로 전체 진척이 계획과 맞는지, 완료가 밀릴지를 말합니다. 문제가 있으면 ‘자세히’에서 원인과 개선책, 로그인한 사람 기준 행동을 펼칩니다. 숫자 나열은 위 카드를 보면 됩니다."
            />
            <Link
              to={`/projects/${projectId}/schedule`}
              className="ml-auto text-[11px] text-brand-600 hover:underline"
            >
              전체 일정 보기 →
            </Link>
          </div>
          <AISummary content={data.ai_summary} tasks={tasks} />
        </div>
      ) : (
        <div className="card p-6 bg-gradient-to-br from-surface-100/40 to-card">
          <div className="flex items-center gap-2">
            <span className="w-7 h-7 rounded-lg bg-brand-500/15 text-brand-600 grid place-items-center animate-pulse">
              <IconSparkles size={15} />
            </span>
            <h3 className="text-sm font-semibold text-ink-900">프로젝트 현황 요약</h3>
            <InfoTip
              corner
              text="프로젝트 데이터를 바탕으로 AI가 생성하는 현황 요약입니다. 지연 원인·리스크·권장 대처를 제공합니다. 최초 1회 생성 후 새로고침 시 표시됩니다."
            />
            <span className="ml-auto text-xs text-slate-400">AI 분석을 준비 중입니다... (새로고침 시 표시)</span>
          </div>
        </div>
      )}

      {/* 지연 / CP / Issue */}
      <div className="grid md:grid-cols-3 gap-4">
        <div className="card p-6">
          <PanelHeader
            title="지연 Task"
            icon={<IconFlag size={15} />}
            hint="계획 종료일보다 예측 종료일이 늦어져 지연 감지된 태스크 목록입니다. +N일은 예상 지연 일수이며, 태스크를 클릭하면 상세를 확인할 수 있습니다."
            action={
              data.delayed_tasks.length > 0 ? (
                <Link to={`/projects/${projectId}/schedule?view=table&filter=delayed`} className="text-xs text-brand-600 hover:underline">
                  전체 보기
                </Link>
              ) : undefined
            }
          />
          {data.delayed_tasks.length === 0 ? (
            <EmptyState>지연 Task가 없습니다</EmptyState>
          ) : (
            <div className="space-y-1.5">
              {data.delayed_tasks.map((t) => (
                <button
                  key={t.task_id}
                  onClick={() => navigate(`/tasks/${t.task_id}`)}
                  className="w-full flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-red-50/60 hover:bg-red-50 transition-colors"
                >
                  <span className="text-[13px] text-ink-700 truncate">{t.title}</span>
                  <DelayMark days={t.delay_days} />
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="card p-6">
          <PanelHeader
            title="크리티컬 패스"
            icon={<IconLink size={15} />}
            hint="태스크 의존성을 따라 프로젝트 전체 완료일을 결정하는 임계 경로입니다. 이 경로의 태스크가 늦어지면 프로젝트 종료일이 그만큼 늦어집니다. float(여유일)은 해당 태스크의 시작 지연 여유분(0이면 여유 없음)입니다."
          />
          {data.critical_path.length === 0 ? (
            <EmptyState>크리티컬 패스 Task가 없습니다</EmptyState>
          ) : (
            <div className="space-y-1">
              {data.critical_path.map((t) => (
                <button
                  key={t.task_id}
                  onClick={() => navigate(`/tasks/${t.task_id}`)}
                  className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-lg hover:bg-surface-50 transition-colors"
                >
                  <span className="text-[13px] text-ink-700 truncate">{t.title}</span>
                  <span className="text-[11px] text-slate-400 shrink-0">float {t.total_float}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="card p-6">
          <PanelHeader
            title="Issue"
            icon={<IconAlert size={15} />}
            hint="문제가 등록된 이슈 태스크입니다. 원인·해결 예정일을 함께 관리하며, 해결 예정일을 지나면 리스크로 반영됩니다."
            action={
data.issues.length > 0 ? (
                <Link to={`/projects/${projectId}/schedule?view=table&filter=unresolved`} className="text-xs text-brand-600 hover:underline">
                  전체 보기
                </Link>
              ) : undefined
            }
          />
          {data.issues.length === 0 ? (
            <EmptyState>Issue가 없습니다</EmptyState>
          ) : (
            <div className="space-y-2">
              {data.issues.map((i) => (
                <button
                  key={i.id}
                  onClick={() => navigate(`/tasks/${i.id}`)}
                  className="w-full text-left px-3 py-2.5 rounded-xl bg-amber-50/60 hover:bg-amber-50 transition-colors"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13px] font-medium text-ink-700 truncate">{i.title}</span>
                    <StatusBadge status={i.status} />
                  </div>
                  {i.cause && <div className="text-xs text-slate-500 mt-1 truncate">원인: {i.cause}</div>}
                  {i.resolve_plan_date && (
                    <div className="text-[11px] text-slate-400 mt-0.5">해결 예정: {i.resolve_plan_date}</div>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* 사용자 작업량 + 최근 변경 */}
      <div className="grid lg:grid-cols-2 gap-4">
        <div className="card p-6">
          <PanelHeader
            title="사용자별 투입 작업량"
            icon={<IconUser size={15} />}
            hint="담당자별 배정 시간과 실제 투입(완료) 시간입니다. 투입 시간 = 배정 시간 × 태스크 최종 진척률(%)로 산정한 정량적 작업량이며, 막대는 투입/배정 비율입니다. 지연·크리티컬 패스 담당 태스크 수도 함께 표시됩니다."
          />
          <div className="space-y-3">
            {data.user_workload.map((u) => (
              <Link
                key={u.user_id}
                to={`/projects/${projectId}/schedule?user=${u.user_id}`}
                className="flex items-center gap-4 px-3 py-2.5 rounded-xl bg-surface-50 hover:bg-surface-100 hover:ring-1 hover:ring-brand-200 transition-all group"
                title={`${u.name} 담당 Task 보기`}
              >
                <div className="w-8 h-8 rounded-full bg-surface-100 ring-1 ring-slate-200 grid place-items-center text-xs font-bold text-ink-700 shrink-0">
                  {u.name?.slice(0, 1)}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-medium text-ink-700 group-hover:text-brand-600 transition-colors">{u.name}</div>
                  <ProgressBar
                    value={Math.min(100, (u.workload_hours > 0 ? (u.done_hours / u.workload_hours) * 100 : 0))}
                    className="mt-1"
                  />
                </div>
                <div className="text-right shrink-0">
                  <div className="text-sm font-bold text-ink-900">{Math.round(u.done_hours)}h 투입</div>
                  <div className="text-[11px] text-slate-500">배정 {Math.round(u.workload_hours)}h · 잔여 {Math.max(0, Math.round(u.workload_hours - u.done_hours))}h</div>
                  <div className="flex gap-1 mt-0.5 justify-end">
                    {u.delayed_tasks > 0 && <Badge tone="red">{u.delayed_tasks} 지연</Badge>}
                    {u.critical_tasks > 0 && <Badge tone="blue">크리티컬 {u.critical_tasks}</Badge>}
                  </div>
                </div>
              </Link>
            ))}
          </div>
        </div>

        <div className="card p-6">
          <PanelHeader
            title="최근 일정 변경"
            icon={<IconList size={15} />}
            hint="일정(계획 시작/종료일 등)이 수정될 때마다 자동 기록되는 변경 이력입니다. 변경 전/후 종료일과 사유를 보여줍니다."
            action={
              data.recent_changes.length > 0 ? (
                <Link to={`/projects/${projectId}/schedule`} className="text-xs text-brand-600 hover:underline">
                  전체 보기
                </Link>
              ) : undefined
            }
          />
          {data.recent_changes.length === 0 ? (
            <EmptyState>변경 이력이 없습니다</EmptyState>
          ) : (
            <div className="space-y-2">
              {data.recent_changes.map((c, i) => (
                <button
                  key={i}
                  onClick={() => navigate(`/tasks/${c.task_id}`)}
                  className="w-full flex items-center justify-between gap-3 px-3 py-2.5 rounded-lg hover:bg-surface-50 transition-colors"
                  title="Task 상세 보기"
                >
                  <div className="min-w-0 text-left">
                    <div className="text-[13px] text-ink-700 hover:text-brand-600">Task #{c.task_id}</div>
                    {c.reason && <div className="text-xs text-slate-400 truncate">{c.reason}</div>}
                  </div>
                  <div className="text-right shrink-0">
                    {c.before_start && c.after_start && c.before_start !== c.after_start && (
                      <div className="text-xs text-slate-500">
                        시작 {c.before_start.slice(5)} → {c.after_start.slice(5)}
                      </div>
                    )}
                    <div className="text-xs font-medium text-ink-700">
                      {c.before_end?.slice(5) ?? '-'} → {c.after_end?.slice(5) ?? '-'}
                    </div>
                    <div className="text-[11px] text-slate-400">{c.changed_at?.slice(0, 16).replace('T', ' ')}</div>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="card p-6">
        <PanelHeader
          title="예측 정확도 · 리스크 적중"
          icon={<IconList size={15} />}
          hint="예측 스냅샷과 실제 완료일의 오차(MAE·편향), 변경 리스크 등급별로 이후 예측이 더 늦어졌는지(적중)를 보여줍니다."
        />
        {accuracy && (
          <div className="grid sm:grid-cols-3 gap-4 text-sm">
            <div>
              <div className="text-xs text-slate-400">예측 이력</div>
              <div className="font-bold text-ink-900">{accuracy.forecast_count}건</div>
              {accuracy.forecast_shift_days != null && (
                <div className="text-xs text-slate-500">
                  최초 예측 → 현재 {accuracy.forecast_shift_days > 0 ? '+' : ''}{accuracy.forecast_shift_days}일
                </div>
              )}
              <ForecastSpark snapshots={accuracy.snapshots} />
            </div>
            <div>
              <div className="text-xs text-slate-400">실제 완료 대비 오차</div>
              {accuracy.actual_finish ? (
                <>
                  <div className="font-bold text-ink-900">±{accuracy.mae_days ?? '-'}일</div>
                  <div className="text-xs text-slate-500">
                    실제 완료 {accuracy.actual_finish.slice(5)} · 편향{' '}
                    {accuracy.bias_days != null && accuracy.bias_days > 0 ? '+' : ''}
                    {accuracy.bias_days ?? '-'}일
                  </div>
                </>
              ) : (
                <div className="text-xs text-slate-500">모든 태스크 완료 후 산출됩니다</div>
              )}
            </div>
            <div>
              <div className="text-xs text-slate-400">변경 리스크 적중 (이후 추가 지연)</div>
              {accuracy.risk_changes.total === 0 ? (
                <div className="text-xs text-slate-500">기록된 변경 리스크가 없습니다</div>
              ) : (
                <div className="flex flex-wrap gap-1.5 mt-1">
                  {(['HIGH', 'MEDIUM', 'LOW'] as const).filter((k) => accuracy.risk_changes.by_level[k]).map((k) => (
                    <span
                      key={k}
                      className={`badge ring-1 ${
                        k === 'HIGH'
                          ? 'bg-red-50 text-red-700 ring-red-200'
                          : k === 'MEDIUM'
                            ? 'bg-amber-100 text-amber-800 ring-amber-300'
                            : 'bg-emerald-50 text-emerald-700 ring-emerald-200'
                      }`}
                    >
                      {k === 'HIGH' ? '위험 높음' : k === 'MEDIUM' ? '주의' : '낮음'}{' '}
                      {accuracy.risk_changes.by_level[k].worsened}/{accuracy.risk_changes.by_level[k].total}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
        {accuracy && accuracy.risk_changes.items.length > 0 && (
          <div className="mt-4 border-t border-slate-100 pt-3">
            <div className="text-xs font-semibold text-slate-500 mb-1.5">최근 변경 리스크 추이</div>
            <ul className="space-y-1 text-xs">
              {accuracy.risk_changes.items.slice(0, 5).map((it) => (
                <li key={it.change_id} className="flex items-center gap-2 text-slate-600 flex-wrap">
                  <span className="text-slate-400 w-20 shrink-0">{it.changed_at?.slice(5, 16).replace('T', ' ')}</span>
                  <Link to={`/tasks/${it.task_id}`} className="text-ink-700 hover:text-brand-600">
                    Task #{it.task_id}
                  </Link>
                  <span className={`badge ring-1 ${accuracyLevelClass(it.level)}`}>
                    {accuracyLevelLabel(it.level)} · {it.score}
                  </span>
                  <span className="tabular-nums">예측 {it.forecast_after?.slice(5) ?? '-'}</span>
                  {it.worsened ? (
                    <span className="text-red-600 font-medium">+{it.later_slip_days}일 추가 지연</span>
                  ) : (
                    <span className="text-slate-400">추가 지연 없음</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  )
}