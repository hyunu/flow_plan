import { describe, expect, it } from 'vitest'
import { toHighlight } from './changeImpact'
import type { ChangeImpact } from '../api/types'

const impact: ChangeImpact = {
  changed_task_id: 7,
  task_before: {},
  task_after: {},
  forecast_delta_days: 7,
  delay_days_before: 0,
  delay_days_after: 3,
  affected_task_ids: [7, 8],
  newly_delayed_task_ids: [8],
}

describe('toHighlight', () => {
  it('저장된 영향을 변경/영향 하이라이트로 변환한다', () => {
    expect(toHighlight({ projectId: 1, taskId: 7, at: 0, impact })).toEqual({
      changedId: 7,
      affectedIds: [7, 8],
    })
  })

  it('저장된 영향이 없으면 null을 돌려준다', () => {
    expect(toHighlight(null)).toBeNull()
  })
})
