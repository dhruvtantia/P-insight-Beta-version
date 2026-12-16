export interface Box { left: number; top: number; right: number; bottom: number; width: number; height: number }
export interface Size { width: number; height: number }

export interface MenuPlacement {
  left: number
  top: number
  side: 'top' | 'bottom'
  /** transform-origin in px, relative to the menu box, pointing at the trigger. */
  originX: number
  originY: number
  maxHeight: number
}

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), Math.max(min, max))

/** Place a popover next to its trigger: below by default, flipped above when it fits better, clamped inside the viewport. */
export function placeMenu({ trigger, menu, viewport, align = 'start', gap = 4, margin = 8 }: {
  trigger: Box; menu: Size; viewport: Size; align?: 'start' | 'end'; gap?: number; margin?: number
}): MenuPlacement {
  const below = viewport.height - trigger.bottom - gap - margin
  const above = trigger.top - gap - margin
  const side = menu.height > below && above > below ? 'top' : 'bottom'
  const room = side === 'bottom' ? below : above
  const height = Math.min(menu.height, Math.max(room, 0))
  const top = side === 'bottom' ? trigger.bottom + gap : trigger.top - gap - height
  const width = Math.min(menu.width, viewport.width - margin * 2)
  const wanted = align === 'end' ? trigger.right - width : trigger.left
  const left = clamp(wanted, margin, viewport.width - margin - width)
  const centre = trigger.left + trigger.width / 2
  return {
    left, top: Math.max(top, margin), side,
    originX: clamp(centre - left, 0, width),
    originY: side === 'bottom' ? 0 : height,
    maxHeight: Math.max(room, 120),
  }
}
