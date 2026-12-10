/**
 * PortfolioRefreshPanel
 * ----------------------
 * Re-import workflow for uploaded portfolios.
 *
 * Embeds the full Upload Wizard steps inline (parse → map → preview → refresh):
 *   1. Drop a new CSV / Excel file
 *   2. (Optional) Review column mapping
 *   3. Preview data
 *   4. Confirm — calls POST /portfolios/{id}/refresh
 *      → auto-creates pre- and post-refresh snapshots
 *      → replaces holdings in place
 *
 * Broker adapters have a separate backend contract; this panel imports files.
 */

'use client'

import React, { useState, useCallback } from 'react'
import {
  Upload, CheckCircle2, AlertCircle, ArrowRight,
  RotateCcw, RefreshCw, Camera, ChevronRight, X,
} from 'lucide-react'
import { UploadDropzone }                     from '@/components/upload/UploadDropzone'
import { ColumnMapper, type ColumnMappingState } from '@/components/upload/ColumnMapper'
import { PortfolioPreviewTable }              from '@/components/upload/PortfolioPreviewTable'
import { DurableJobPanel } from '@/components/upload/DurableJobPanel'
import { ImportRetryNotice } from '@/components/upload/ImportRetryNotice'
import type { ApiParseResponse } from '@/generated/api-contracts'
import { portfolioMgmtApi, uploadApi }       from '@/services/api'
import { cn }                                from '@/lib/utils'
import type { PortfolioMeta } from '@/types'

// ─── Types ─────────────────────────────────────────────────────────────────────

type Step = 'drop' | 'mapping' | 'preview' | 'refreshing' | 'done' | 'error'

type ParseResult = ApiParseResponse

// ─── Step indicator ────────────────────────────────────────────────────────────

const STEPS = ['New file', 'Columns', 'Preview', 'Re-import'] as const

function StepIndicator({ current }: { current: Step }) {
  const idx = ({ drop: 0, mapping: 1, preview: 2, refreshing: 3, done: 3, error: 0 } as const)[current]
  return (
    <div className="flex items-center gap-0 mb-6">
      {STEPS.map((label, i) => {
        const done   = i < idx
        const active = i === idx
        return (
          <div key={label} className="flex items-center">
            <div className="flex items-center gap-1.5">
              <div className={cn(
                'flex h-6 w-6 items-center justify-center rounded-full text-[10px] font-bold transition-colors',
                done   ? 'bg-emerald-500 text-white'
                  : active ? 'bg-indigo-600 text-white'
                  : 'bg-slate-100 text-slate-400',
              )}>
                {done ? <CheckCircle2 className="h-3.5 w-3.5" /> : i + 1}
              </div>
              <span className={cn(
                'text-xs font-medium hidden sm:block',
                active ? 'text-slate-900' : done ? 'text-emerald-600' : 'text-slate-400',
              )}>
                {label}
              </span>
            </div>
            {i < STEPS.length - 1 && (
              <ChevronRight className="h-3.5 w-3.5 text-slate-300 mx-1.5 shrink-0" />
            )}
          </div>
        )
      })}
    </div>
  )
}

// ─── Main component ────────────────────────────────────────────────────────────

export interface PortfolioRefreshPanelProps {
  portfolio:   PortfolioMeta
  onSuccess?:  (updatedMeta: PortfolioMeta) => void
  onCancel?:   () => void
  className?:  string
}

const REQUIRED = ['ticker', 'quantity', 'average_cost']

export function PortfolioRefreshPanel({
  portfolio,
  onSuccess,
  onCancel,
  className,
}: PortfolioRefreshPanelProps): React.ReactElement {
  const [step,         setStep]         = useState<Step>('drop')
  const [file,         setFile]         = useState<File | null>(null)
  const [parseResult,  setParseResult]  = useState<ParseResult | null>(null)
  const [mapping,      setMapping]      = useState<ColumnMappingState>({})
  const [doneMsg,      setDoneMsg]      = useState<string>('')
  const [errorMsg,     setErrorMsg]     = useState<string | null>(null)
  const [loading,      setLoading]      = useState(false)
  const [confirmFailed, setConfirmFailed] = useState(false)
  const [expectedRevision, setExpectedRevision] = useState<number | undefined>()

  // Step 1 → parse
  const handleFile = useCallback(async (f: File) => {
    setFile(f)
    setParseResult(null)
    setMapping({})
    setConfirmFailed(false)
    setExpectedRevision(portfolio.active_revision_id ?? undefined)
    setErrorMsg(null)
    setLoading(true)
    try {
      const data = await uploadApi.parse<ParseResult>(f)
      setParseResult(data)
      setMapping(data.detected_mapping)
      setStep(data.high_confidence ? 'preview' : 'mapping')
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : 'File read failed')
      setStep('error')
    } finally {
      setLoading(false)
    }
  }, [portfolio.active_revision_id])

  const handlePreview = useCallback(async () => {
    if (!file) return
    setLoading(true)
    setErrorMsg(null)
    try {
      const data = await uploadApi.parse(file, mapping)
      setParseResult(data)
      setMapping(data.detected_mapping)
      setStep('preview')
    } catch (error) {
      setErrorMsg(error instanceof Error ? error.message : 'Preview unavailable')
    } finally {
      setLoading(false)
    }
  }, [file, mapping])

  // Step 3 → refresh
  const handleRefresh = useCallback(async () => {
    if (!file || !parseResult) return
    setConfirmFailed(false)
    setLoading(true)
    setStep('refreshing')
    try {
      const result = await portfolioMgmtApi.refresh(portfolio.id, file, mapping,
        parseResult.source_digest, parseResult.import_command_id, expectedRevision)
      setDoneMsg(result.message)
      // Fetch updated portfolio meta
      const updated = await portfolioMgmtApi.getById(portfolio.id)
      setStep('done')
      onSuccess?.(updated)
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : 'Refresh failed')
      setConfirmFailed(true)
      setStep('error')
    } finally {
      setLoading(false)
    }
  }, [file, parseResult, mapping, portfolio.id, onSuccess, expectedRevision])

  const reset = useCallback(() => {
    setStep('drop')
    setConfirmFailed(false)
    setExpectedRevision(undefined)
    setFile(null)
    setParseResult(null)
    setMapping({})
    setErrorMsg(null)
  }, [])

  const missingRequired = REQUIRED.filter((f) => !mapping[f])
  const canProceed = missingRequired.length === 0
  const importable = (parseResult?.rows_valid ?? 0) + (parseResult?.rows_valid_with_warning ?? 0)

  return (
    <div className={cn('rounded-xl border border-slate-200 bg-white', className)}>
      {/* Header */}
      <div className="flex items-center justify-between px-5 pt-4 pb-3 border-b border-slate-100">
        <div className="flex items-center gap-2">
          <RefreshCw className="h-4 w-4 text-indigo-500" />
          <p className="text-sm font-semibold text-slate-800">
            Re-import into <span className="text-indigo-600">{portfolio.name}</span>
          </p>
        </div>
        {onCancel && (
          <button
            onClick={onCancel}
            className="text-slate-400 hover:text-slate-600 transition-colors"
            aria-label="Cancel"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      <div className="p-5 space-y-5">
        <StepIndicator current={step} />

        {/* Step: drop */}
        {(step === 'drop' || (step === 'error' && !confirmFailed)) && (
          <>
            <div className="rounded-lg border border-amber-100 bg-amber-50 px-3 py-2 text-xs text-amber-700 flex items-start gap-2">
              <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold">This will replace all current holdings</p>
                <p className="mt-0.5">Your current data will be preserved as a snapshot before the re-import.</p>
              </div>
            </div>
            <UploadDropzone onFile={handleFile} disabled={loading} error={step === 'error' ? errorMsg : null} />
            {loading && (
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <div className="h-3.5 w-3.5 rounded-full border-2 border-indigo-400 border-t-transparent animate-spin" />
                Parsing file…
              </div>
            )}
          </>
        )}

        {/* Step: mapping */}
        {step === 'mapping' && parseResult && (
          <>
            <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 flex items-start gap-2">
              <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
              Some columns could not be auto-detected. Review the mapping before continuing.
            </div>
            <ColumnMapper
              columnNames={parseResult.column_names}
              mapping={mapping}
              ambiguous={parseResult.ambiguous_fields}
              onChange={setMapping}
            />
            <div className="flex items-center justify-between pt-2 border-t border-slate-100">
              <button onClick={reset} className="flex items-center gap-1.5 text-xs text-slate-500 hover:text-slate-700">
                <RotateCcw className="h-3 w-3" /> Start over
              </button>
              <button
                onClick={handlePreview}
                disabled={!canProceed || loading}
                className={cn(
                  'flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all',
                  canProceed
                    ? 'bg-indigo-600 text-white hover:bg-indigo-700'
                    : 'bg-slate-100 text-slate-400 cursor-not-allowed',
                )}
              >
                Preview <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
            {errorMsg && <p role="alert" className="text-xs text-red-600">{errorMsg}</p>}
          </>
        )}

        {/* Step: preview */}
        {step === 'preview' && parseResult && (
          <>
            <PortfolioPreviewTable
              rows={parseResult.preview_rows}
              rowCount={parseResult.row_count}
            />
            <div className="rounded-lg border border-indigo-100 bg-indigo-50 px-3 py-2 text-xs text-indigo-700">
              <p className="font-semibold mb-0.5">What happens next</p>
              <p>
                {importable} row{importable !== 1 ? 's' : ''} can be imported; {parseResult.rows_invalid ?? 0} will be rejected.
                A <span className="font-semibold">pre-refresh snapshot</span> is saved automatically.
              </p>
            </div>
            {parseResult.rejected_rows.length > 0 && <div className="text-xs text-red-700">
              <p>Rejected rows (showing up to 5 of {parseResult.rows_invalid}):</p>
              <ul>{parseResult.rejected_rows.slice(0, 5).map(row => <li key={row.row_index}>
                Data row {row.row_index + 1}: {row.reasons.join('; ')}
              </li>)}</ul>
            </div>}
            <div className="flex items-center justify-between pt-2 border-t border-slate-100">
              <button
                onClick={() => setStep(parseResult.high_confidence ? 'drop' : 'mapping')}
                className="flex items-center gap-1.5 text-xs text-slate-500 hover:text-slate-700"
              >
                <RotateCcw className="h-3 w-3" /> Back
              </button>
              <button
                onClick={handleRefresh}
                disabled={loading || importable === 0}
                className="flex items-center gap-2 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 transition-colors"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Re-import {importable} holding{importable !== 1 ? 's' : ''}
              </button>
            </div>
          </>
        )}

        {/* Step: refreshing */}
        {step === 'error' && confirmFailed && <ImportRetryNotice
          message={errorMsg ?? 'Refresh response unavailable'} onRetry={handleRefresh}
          onReset={reset} disabled={loading} />}
        {step === 'refreshing' && (
          <div className="flex flex-col items-center gap-3 py-8 text-center">
            <div className="h-10 w-10 rounded-full border-4 border-indigo-400 border-t-transparent animate-spin" />
            <p className="text-sm font-medium text-slate-700">Re-importing portfolio…</p>
            <p className="text-xs text-slate-400">Saving snapshot and replacing holdings</p>
          </div>
        )}

        {/* Step: done */}
        {step === 'done' && (
          <div className="flex flex-col items-center gap-4 py-6 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-emerald-100">
              <CheckCircle2 className="h-7 w-7 text-emerald-500" />
            </div>
            <div>
              <p className="text-sm font-bold text-slate-900">Re-import successful</p>
              <p className="text-xs text-slate-500 mt-1">{doneMsg}</p>
            </div>
            <div className="rounded-lg bg-indigo-50 border border-indigo-100 px-3 py-2 text-xs text-indigo-700 text-left w-full">
              <span className="flex items-center gap-1.5 font-medium mb-1">
                <Camera className="h-3.5 w-3.5" /> Snapshots saved
              </span>
              A pre-refresh and post-refresh snapshot were created automatically so you can track what changed.
            </div>
            <DurableJobPanel portfolioId={portfolio.id} />
            <button
              onClick={reset}
              className="text-xs text-indigo-600 hover:text-indigo-800 font-medium transition-colors"
            >
              Re-import another file
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
