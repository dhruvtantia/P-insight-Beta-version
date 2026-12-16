/** Arrow-key navigation for menus (vertical) and segmented controls (horizontal). Returns null when the key is not handled. */
export function moveIndex(current: number, key: string, count: number, axis: 'vertical' | 'horizontal' = 'vertical'): number | null {
  if (count <= 0) return null
  const next = axis === 'vertical' ? 'ArrowDown' : 'ArrowRight'
  const prev = axis === 'vertical' ? 'ArrowUp' : 'ArrowLeft'
  if (key === next) return (current + 1) % count
  if (key === prev) return (current - 1 + count) % count
  if (key === 'Home') return 0
  if (key === 'End') return count - 1
  return null
}
