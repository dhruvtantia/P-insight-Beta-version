'use client'

import { createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode, type Ref } from 'react'
import { createPortal } from 'react-dom'
import { Check } from 'lucide-react'
import { cn } from '@/lib/utils'
import { placeMenu, type MenuPlacement } from '@/lib/menuPlacement'
import { moveIndex } from '@/lib/roving'

export interface MenuTriggerProps {
  ref: Ref<HTMLButtonElement>
  onClick: () => void
  onKeyDown: (event: React.KeyboardEvent) => void
  'aria-haspopup': 'menu'
  'aria-expanded': boolean
  'aria-controls': string | undefined
}

const CloseContext = createContext<() => void>(() => {})
const ITEM = '[role^="menuitem"]:not([disabled])'

/**
 * One popover menu for the whole app. Opens from its trigger (transform-origin at the trigger edge),
 * flips above / clamps inside the viewport, closes on Escape, outside click, Tab and resize,
 * and supports arrow / Home / End keys. Animation is skipped for prefers-reduced-motion.
 */
export function Menu({ trigger, children, align = 'start', width = 224, label, className }: {
  trigger: (props: MenuTriggerProps, open: boolean) => ReactNode
  children: ReactNode | ((api: { close: () => void }) => ReactNode)
  align?: 'start' | 'end'
  width?: number
  label: string
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const [placement, setPlacement] = useState<MenuPlacement | null>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const id = useId()
  const close = useCallback((restoreFocus = true) => {
    setOpen(false); setPlacement(null)
    if (restoreFocus) triggerRef.current?.focus()
  }, [])

  const reposition = useCallback(() => {
    const t = triggerRef.current, p = panel.current
    if (!t || !p) return
    const r = t.getBoundingClientRect()
    setPlacement(placeMenu({
      trigger: r, menu: { width, height: p.scrollHeight },
      viewport: { width: window.innerWidth, height: window.innerHeight }, align,
    }))
  }, [width, align])

  useLayoutEffect(() => { if (open) reposition() }, [open, reposition])

  useEffect(() => {
    if (!open) return
    const items = () => Array.from(panel.current?.querySelectorAll<HTMLElement>(ITEM) ?? [])
    const first = items().find(el => el.getAttribute('aria-checked') === 'true') ?? items()[0]
    first?.focus({ preventScroll: true })
    const down = (event: MouseEvent) => {
      const target = event.target as Node
      if (!panel.current?.contains(target) && !triggerRef.current?.contains(target)) close(false)
    }
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); close(); return }
      if (event.key === 'Tab') { close(false); return }
      const list = items()
      if (!list.length) return
      const next = moveIndex(list.indexOf(document.activeElement as HTMLElement), event.key, list.length)
      if (next !== null) { event.preventDefault(); list[next].focus() }
    }
    const away = () => close(false)
    document.addEventListener('mousedown', down)
    document.addEventListener('keydown', key)
    window.addEventListener('resize', reposition)
    window.addEventListener('scroll', away, true)
    return () => {
      document.removeEventListener('mousedown', down); document.removeEventListener('keydown', key)
      window.removeEventListener('resize', reposition); window.removeEventListener('scroll', away, true)
    }
  }, [open, close, reposition])

  const props: MenuTriggerProps = {
    ref: triggerRef,
    onClick: () => (open ? close(false) : setOpen(true)),
    onKeyDown: event => { if (event.key === 'ArrowDown' && !open) { event.preventDefault(); setOpen(true) } },
    'aria-haspopup': 'menu', 'aria-expanded': open, 'aria-controls': open ? id : undefined,
  }
  return <>
    {trigger(props, open)}
    {open && typeof document !== 'undefined' && createPortal(
      <div ref={panel} id={id} role="menu" aria-label={label}
        style={{
          position: 'fixed', width, left: placement?.left ?? 0, top: placement?.top ?? 0,
          maxHeight: placement?.maxHeight, // placed in a layout effect, before first paint
          transformOrigin: placement ? `${placement.originX}px ${placement.originY}px` : undefined,
        }}
        className={cn('z-50 max-w-[calc(100vw-1rem)] overflow-y-auto rounded-xl border border-slate-200 bg-white p-1.5 shadow-lg motion-safe:animate-menu-in', className)}>
        <CloseContext.Provider value={close}>
          {typeof children === 'function' ? children({ close }) : children}
        </CloseContext.Provider>
      </div>, document.body)}
  </>
}

export function MenuItem({ checked, onSelect, className, children, ...rest }: Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'onSelect'> & {
  checked?: boolean; onSelect: () => void
}) {
  const close = useContext(CloseContext)
  return <button type="button" role={checked === undefined ? 'menuitem' : 'menuitemradio'} aria-checked={checked} tabIndex={-1} {...rest}
    onClick={() => { onSelect(); close() }}
    className={cn('flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm text-slate-800 hover:bg-slate-50 focus-visible:bg-slate-100 focus-visible:outline-none disabled:opacity-50',
      checked && 'bg-indigo-50 font-semibold text-indigo-900', className)}>
    <span className="min-w-0 flex-1 truncate">{children}</span>
    {checked && <Check aria-hidden="true" className="h-4 w-4 shrink-0 text-indigo-700" />}
  </button>
}
