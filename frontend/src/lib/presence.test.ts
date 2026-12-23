import { describe, expect, it } from 'vitest'
import { othersOf } from './presence'
import type { PresenceEntry } from '../api/types'

describe('othersOf', () => {
  it('본인(is_self)을 제외한 다른 편집자만 남긴다', () => {
    const entries: PresenceEntry[] = [
      { user_id: 1, user_name: '나', is_self: true, updated_at: '2026-12-23T00:00:00' },
      { user_id: 2, user_name: '김철수', task_id: 12, updated_at: '2026-12-23T00:00:00' },
    ]
    expect(othersOf(entries)).toEqual([entries[1]])
  })

  it('빈 목록은 빈 배열을 돌려준다', () => {
    expect(othersOf([])).toEqual([])
  })
})
