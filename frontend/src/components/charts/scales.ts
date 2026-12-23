/** Chart colour roles from the validated reference palette (light surface #ffffff). */
export const SERIES = ['#257de0', '#f47230', '#00b894'] as const
export const GRID = '#e7e7e7'
export const AXIS = '#c2c2c2'
export const INK = '#15191f'
export const INK_2 = '#4a515c'
export const INK_3 = '#7a808a'

const SEQ = ['#cce3fd', '#b6d5f8', '#9dc8f7', '#84b9f3', '#6aabf1', '#519ced', '#338ced', '#257de0', '#2370cd', '#1b64be', '#1757ac', '#0f4a96', '#0e3d7e']
const MID = [0xef, 0xef, 0xef]
const BLUE = [0x1b, 0x64, 0xbe]
const RED = [0xc4, 0x34, 0x35]

const hex = (c: number[]) => '#' + c.map((x) => Math.round(x).toString(16).padStart(2, '0')).join('')
const mix = (a: number[], b: number[], t: number) => a.map((x, i) => x + (b[i] - x) * t)

/** Sequential single-hue blue, light -> dark; t in [0,1]. */
export function sequential(t: number): string {
  const i = Math.max(0, Math.min(SEQ.length - 1, Math.round(t * (SEQ.length - 1))))
  return SEQ[i]
}

/** Diverging blue (negative) <- gray midpoint -> red (positive); v in [-1, 1]. */
export function diverging(v: number): string {
  const t = Math.max(-1, Math.min(1, v))
  return hex(t < 0 ? mix(MID, BLUE, -t) : mix(MID, RED, t))
}

/** Text ink that stays readable on a fill (relative luminance threshold). */
export function inkOn(fill: string): string {
  const n = parseInt(fill.slice(1), 16)
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((c) => {
    const s = c / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.36 ? INK : '#ffffff'
}
