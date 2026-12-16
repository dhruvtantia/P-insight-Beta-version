'use client'

import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { moveIndex } from '@/lib/roving'

export interface SegmentOption<T extends string> { value: T; label: ReactNode; icon?: React.ElementType; ariaLabel?: string }

/**
 * The one toggle / segmented control. The selected pill glides to the new option
 * (no glide for prefers-reduced-motion). Arrow keys move the selection.
 */
export function SegmentedToggle<T extends string>({ value, onChange, options, label, disabled, size = 'md', className }: {
  value: T; onChange: (value: T) => void; options: SegmentOption<T>[]; label: string
  disabled?: boolean; size?: 'sm' | 'md'; className?: string
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const [pill, setPill] = useState<{ x: number; w: number } | null>(null)
  const [ready, setReady] = useState(false)
  const index = Math.max(options.findIndex(option => option.value === value), 0)

  useLayoutEffect(() => {
    const measure = () => {
      const el = refs.current[index]
      if (el) setPill({ x: el.offsetLeft, w: el.offsetWidth })
    }
    measure()
    const frame = requestAnimationFrame(() => setReady(true)) // first paint places the pill without gliding
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure)
    refs.current.forEach(el => el && observer?.observe(el))
    return () => { cancelAnimationFrame(frame); observer?.disconnect() }
  }, [index, options.length])

  const choose = (event: React.KeyboardEvent, from: number) => {
    const next = moveIndex(from, event.key, options.length, 'horizontal')
    if (next === null || disabled) return
    event.preventDefault(); onChange(options[next].value); refs.current[next]?.focus()
  }
  return <div role="radiogroup" aria-label={label} className={cn('relative inline-flex items-center rounded-lg border border-slate-200 bg-slate-100 p-0.5', className)}>
    {pill && <span aria-hidden="true" style={{ transform: `translateX(${pill.x}px)`, width: pill.w }}
      className={cn('absolute bottom-0.5 left-0 top-0.5 rounded-md bg-indigo-600 shadow-sm', ready && 'transition-[transform,width] duration-200 ease-out motion-reduce:transition-none')} />}
    {options.map((option, i) => {
      const Icon = option.icon
      const selected = i === index
      return <button key={option.value} ref={el => { refs.current[i] = el }} type="button" role="radio" disabled={disabled}
        aria-label={option.ariaLabel} aria-checked={selected}
        tabIndex={selected ? 0 : -1} onClick={() => onChange(option.value)} onKeyDown={event => choose(event, i)}
        className={cn('relative z-10 flex items-center justify-center gap-1.5 rounded-md font-semibold transition-colors duration-200 disabled:opacity-40 motion-reduce:transition-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-indigo-500',
          size === 'sm' ? 'px-2.5 py-1 text-[11px]' : 'px-3 py-1.5 text-xs sm:text-sm',
          selected ? 'text-white' : 'text-slate-600 hover:text-slate-900')}>
        {Icon && <Icon aria-hidden="true" className="h-4 w-4" />}{option.label}
      </button>
    })}
  </div>
}
