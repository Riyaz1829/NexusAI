import { describe, expect, it } from 'vitest'
import { algorithmName, parseTs } from './format'

describe('format', () => {
  it('reads naive server timestamps as UTC', () => {
    expect(parseTs('2026-12-23T07:53:00').toISOString()).toBe('2026-12-23T07:53:00.000Z')
    expect(parseTs('2026-12-23T07:53:00+01:00').toISOString()).toBe('2026-12-23T06:53:00.000Z')
  })
  it('names algorithms properly', () => {
    expect(algorithmName('kmeans')).toBe('K-Means')
    expect(algorithmName('torch_mlp')).toBe('PyTorch MLP')
    expect(algorithmName('gradient_boosting')).toBe('Gradient Boosting')
  })
})
