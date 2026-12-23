import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { AISummary } from './AISummary'

const withMeta = (meta: Record<string, unknown>) =>
  JSON.stringify({ personalized: true, brief: '요약 문장입니다.', ai_meta: meta })

describe('AISummary', () => {
  it('AI 해설이면 AI 배지와 생성 시각을 보여준다', () => {
    render(
      <AISummary
        content={withMeta({ basis: 'ai', reason: 'ok', generated_at: '2026-12-23T06:20:52' })}
      />,
    )
    expect(screen.getByText('AI 해설')).toBeInTheDocument()
    expect(screen.getByText(/생성 12-23 06:20/)).toBeInTheDocument()
    expect(screen.getByText('요약 문장입니다.')).toBeInTheDocument()
  })

  it('결정적 폴백이면 배지와 폴백 사유를 보여준다', () => {
    render(
      <AISummary
        content={withMeta({
          basis: 'deterministic-fallback',
          reason: 'numbers_mismatch',
          generated_at: '2026-12-23T06:20:52',
          extra: ['2099'],
        })}
      />,
    )
    expect(screen.getByText('결정적 브리핑')).toBeInTheDocument()
    expect(screen.getByText(/AI 폴백: AI 숫자 검증 불일치/)).toBeInTheDocument()
  })
})
