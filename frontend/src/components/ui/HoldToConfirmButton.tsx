'use client'

import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { cn } from '@/lib/utils'
import { HOLD_MS, holdProgress } from '@/lib/holdToConfirm'

/**
 * Press and hold (pointer, or hold Space / Enter) to confirm. Releasing, leaving or blurring cancels.
 * The fill is a progress indicator, not decoration, so it also runs under prefers-reduced-motion.
 * Always pair with a non-hold alternative (see ConfirmDialog's type-to-confirm field).
 */
export function HoldToConfirmButton({ label, onConfirm, disabled, className }: {
  label: string; onConfirm: () => void; disabled?: boolean; className?: string
}) {
  const [progress, setProgress] = useState(0)
  const start = useRef<number | null>(null)
  const frame = useRef(0)
  const hint = useId()
  const confirm = useRef(onConfirm)
  confirm.current = onConfirm

  const cancel = useCallback(() => {
    start.current = null; cancelAnimationFrame(frame.current); setProgress(0)
  }, [])
  const tick = useCallback(() => {
    if (start.current === null) return
    const p = holdProgress(start.current, performance.now())
    setProgress(p)
    if (p >= 1) { cancel(); confirm.current(); return }
    frame.current = requestAnimationFrame(tick)
  }, [cancel])
  const begin = useCallback(() => {
    if (disabled || start.current !== null) return
    start.current = performance.now(); frame.current = requestAnimationFrame(tick)
  }, [disabled, tick])
  useEffect(() => cancel, [cancel])

  return <span className="inline-flex flex-col gap-1">
    <button type="button" disabled={disabled} aria-describedby={hint} data-holding={progress > 0 || undefined}
      onPointerDown={event => { if (event.button === 0) { try { event.currentTarget.setPointerCapture(event.pointerId) } catch { /* capture is a nicety */ } begin() } }}
      onPointerUp={cancel} onPointerCancel={cancel} onLostPointerCapture={cancel} onBlur={cancel}
      onContextMenu={event => event.preventDefault()}
      onKeyDown={event => { if (event.key === ' ' || event.key === 'Enter') { event.preventDefault(); if (!event.repeat) begin() } }}
      onKeyUp={event => { if (event.key === ' ' || event.key === 'Enter') cancel() }}
      className={cn('relative select-none overflow-hidden rounded-md bg-red-700 px-4 py-2 text-sm font-semibold text-white touch-none disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-700', className)}>
      <span aria-hidden="true" className="absolute inset-y-0 left-0 bg-red-950/60" style={{ width: `${progress * 100}%` }} />
      <span className="relative">{progress > 0 ? 'Keep holding…' : label}</span>
    </button>
    <span id={hint} className="text-xs text-slate-600">Press and hold for {(HOLD_MS / 1000).toFixed(1)} seconds.</span>
  </span>
}
