/**
 * ColumnMapper
 * -------------
 * Shows the auto-detected column mapping and lets the user correct it.
 * Renders a row per canonical field with a <select> dropdown of all original
 * column names (plus "— Not mapped —").
 *
 * Props:
 *   columnNames:     all original column names from the file
 *   mapping:         canonical_field → original_col (null = not mapped)
 *   ambiguous:       list of canonical fields where detection is uncertain
 *   onChange(m):     called whenever the user changes a mapping
 */

'use client'

import { AlertTriangle, CheckCircle2 } from 'lucide-react'
import { cn } from '@/lib/utils'

export type ColumnMappingState = Record<string, string | null>

interface ColumnMapperProps {
  columnNames: string[]
  mapping:     ColumnMappingState
  ambiguous:   string[]
  onChange:    (updated: ColumnMappingState) => void
  disabled?: boolean
}

const FIELD_META: Record<string, { label: string; required: boolean; description: string }> = {
  ticker:        { label: 'Ticker / Symbol',   required: true,  description: 'Stock symbol or NSE/BSE code' },
  name:          { label: 'Company Name',       required: false, description: 'Optional; defaults to the ticker' },
  quantity:      { label: 'Quantity',           required: true,  description: 'Shares or units; up to 6 decimal places' },
  average_cost:  { label: 'Average Cost',       required: true,  description: 'INR per share or unit; up to 4 decimal places' },
  current_price: { label: 'Current Price',      required: false, description: 'Optional: latest market price' },
  asset_class:   { label: 'Asset Class', required: false, description: 'Equity or ETF; blank/absent declarations default to Equity' },
  sector:        { label: 'Sector / Industry',  required: false, description: 'Optional: sector classification' },
  industry:      { label: 'Industry', required: false, description: 'Optional: industry classification' },
  purchase_date: { label: 'Purchase Date', required: false, description: 'Optional: unambiguous calendar date; YYYY-MM-DD recommended' },
  notes:         { label: 'Notes', required: false, description: 'Optional: annotations up to 2,000 characters' },
}

const FIELD_ORDER = ['ticker', 'name', 'quantity', 'average_cost', 'current_price', 'asset_class', 'sector', 'industry', 'purchase_date', 'notes']

export function ColumnMapper({ columnNames, mapping, ambiguous, onChange, disabled = false }: ColumnMapperProps) {
  const claimedByOthers = (fieldKey: string) =>
    new Set(
      Object.entries(mapping)
        .filter(([k, v]) => k !== fieldKey && v !== null)
        .map(([, v]) => v)
    )

  function handleChange(field: string, value: string) {
    onChange({ ...mapping, [field]: value === '' ? null : value })
  }

  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-500 mb-3">
        Review the detected column mapping. Correct any mismatches before importing.
      </p>

      <div role="region" aria-label="Scrollable column mapping" tabIndex={0} className="rounded-lg border border-slate-200 overflow-x-auto">
        <table aria-label="Column mapping" className="w-full text-sm">
          <thead>
            <tr className="bg-slate-50 border-b border-slate-100">
              <th className="px-4 py-2.5 text-left text-[11px] font-semibold text-slate-500 uppercase tracking-wide">
                Field
              </th>
              <th className="px-4 py-2.5 text-left text-[11px] font-semibold text-slate-500 uppercase tracking-wide">
                Mapped to column
              </th>
              <th className="px-4 py-2.5 w-[28px]" />
            </tr>
          </thead>
          <tbody>
            {FIELD_ORDER.map((fieldKey, idx) => {
              const meta       = FIELD_META[fieldKey]
              const selected   = mapping[fieldKey] ?? ''
              const isAmbig    = ambiguous.includes(fieldKey)
              const isMapped   = !!selected
              const isMissing  = meta.required && !isMapped
              const taken      = claimedByOthers(fieldKey)

              return (
                <tr
                  key={fieldKey}
                  className={cn(
                    'border-b border-slate-50',
                    idx % 2 === 0 ? 'bg-white' : 'bg-slate-50/30',
                  )}
                >
                  {/* Field label */}
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium text-slate-800">{meta.label}</span>
                      {meta.required && (
                        <span className="text-[10px] text-red-700 font-semibold">required</span>
                      )}
                    </div>
                    <p className="text-[11px] text-slate-600 mt-0.5">{meta.description}</p>
                  </td>

                  {/* Column selector */}
                  <td className="px-4 py-3">
                    <select
                      aria-label={meta.label + ' column'}
                      disabled={disabled}
                      value={selected}
                      onChange={(e) => handleChange(fieldKey, e.target.value)}
                      className={cn(
                        'w-full rounded-md border px-2.5 py-1.5 text-sm',
                        'focus:outline-none focus:ring-2 focus:ring-indigo-400/50 transition-colors',
                        isMissing
                          ? 'border-red-300 bg-red-50 text-red-700'
                          : isAmbig && isMapped
                          ? 'border-amber-300 bg-amber-50 text-amber-800'
                          : isMapped
                          ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                          : 'border-slate-200 bg-white text-slate-500',
                      )}
                    >
                      <option value="">— Not mapped —</option>
                      {columnNames.map((col) => (
                        <option
                          key={col}
                          value={col}
                          disabled={taken.has(col) && col !== selected}
                        >
                          {col}{taken.has(col) && col !== selected ? ' (used)' : ''}
                        </option>
                      ))}
                    </select>
                  </td>

                  {/* Status icon */}
                  <td className="px-3 py-3 text-center">
                    {isMissing ? (
                      <span title="Required — please map this column">
                        <AlertTriangle className="h-4 w-4 text-red-400" />
                      </span>
                    ) : isAmbig ? (
                      <span title="Auto-detected (uncertain) — please verify">
                        <AlertTriangle className="h-4 w-4 text-amber-400" />
                      </span>
                    ) : isMapped ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                    ) : (
                      <span className="h-4 w-4 block rounded-full bg-slate-200" />
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
