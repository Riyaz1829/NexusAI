import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AnswerBlock } from './Documents'

const cite = { block: 1, document_id: 4, filename: 'returns_policy.pdf', page_number: 2, chunk_id: 17, chunk_index: 3, similarity: 0.71, quote: 'within 30 days' }

describe('AnswerBlock', () => {
  it('turns verified [n] markers into source buttons and leaves unknown markers as text', async () => {
    const u = userEvent.setup()
    const onCite = vi.fn()
    render(<AnswerBlock text="Refunds are accepted within 30 days [1]. See also [7]." citations={[cite]} meta={{ status: 'answered', verification: 'verified', mode: 'llm', provider: 'ollama:llama3.2' }} onCite={onCite} />)
    expect(screen.getByText('Citations verified')).toBeInTheDocument()
    const marker = screen.getByRole('button', { name: '1' })
    expect(marker).toHaveAttribute('title', 'returns_policy.pdf, page 2')
    await u.click(marker)
    expect(onCite).toHaveBeenCalledWith(cite)
    expect(screen.getByText('[7]').tagName).toBe('SPAN') // no source 7: stays plain text
    expect(screen.queryByRole('button', { name: '7' })).toBeNull()
    expect(screen.getByText('returns_policy.pdf, p. 2')).toBeInTheDocument()
  })

  it('labels a not-found answer and backend attribution honestly', () => {
    const { rerender } = render(<AnswerBlock text="Not found." citations={[]} meta={{ status: 'not_found', reason: 'no passage within threshold' }} onCite={() => {}} />)
    expect(screen.getByText('Not found in your documents')).toBeInTheDocument()
    expect(screen.getByText('Reason: no passage within threshold.')).toBeInTheDocument()
    rerender(<AnswerBlock text="GBP 140 [1]" citations={[cite]} meta={{ status: 'answered', verification: 'attributed', mode: 'llm' }} onCite={() => {}} />)
    expect(screen.getByText('Sources attributed by backend')).toBeInTheDocument()
  })
})
