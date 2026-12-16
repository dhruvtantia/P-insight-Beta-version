'use client'

import { SkeletonCard } from '@/components/ui/Skeleton'
import { Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { useAuth } from '@/context/AuthContext'
import { usePortfolios } from '@/hooks/usePortfolios'
import { useDataModeStore } from '@/store/dataModeStore'
import { uploadApi, portfolioMgmtApi, ApiError } from '@/services/api'
import { UploadDropzone } from './UploadDropzone'
import { ColumnMapper, type ColumnMappingState } from './ColumnMapper'
import { PortfolioPreviewTable } from './PortfolioPreviewTable'
import { ImportRetryNotice } from './ImportRetryNotice'
import { DurableJobPanel, isTerminalJob } from './DurableJobPanel'
import { progressFromSearch, progressUrl, readProgress, writeProgress, readPending, writePending, settlePending,
  type SavedProgress, type PendingImport } from '@/lib/uploadProgress'
import type { ApiParseResponse, ApiDurableJobStatus } from '@/generated/api-contracts'
import type { PortfolioMeta } from '@/types'

type Step = 'file' | 'mapping' | 'preview' | 'saving' | 'saved'

interface UploadWizardProps {
  refreshPortfolio?: PortfolioMeta; onSaved?: (portfolio: PortfolioMeta) => void; onCancel?: () => void
}

export function UploadWizard(props: UploadWizardProps) {
  return <Suspense fallback={<div role="status" aria-busy="true"><span className="sr-only">Loading import progress…</span><SkeletonCard lines={4} /></div>}><WizardBody {...props} /></Suspense>
}

function WizardBody({ refreshPortfolio, onSaved, onCancel }: UploadWizardProps) {
  const router = useRouter()
  const query = useSearchParams().toString()
  const { user } = useAuth()
  const owner = user?.id ?? ''
  const { refetch: refreshSelection, activate, activePortfolioId } = usePortfolios()
  const [step, setStep] = useState<Step>('file')
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ApiParseResponse | null>(null)
  const [mapping, setMapping] = useState<ColumnMappingState>({})
  const [progress, setProgress] = useState<SavedProgress | null>(null)
  const [currentRevision, setCurrentRevision] = useState<number | null>(null)
  const [expectedRevision, setExpectedRevision] = useState<number | undefined>()
  const [pending, setPending] = useState<PendingImport | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [retry, setRetry] = useState(false)
  const [loading, setLoading] = useState(false)
  const [storageWarning, setStorageWarning] = useState(false)
  const working = useRef(false)
  const leaving = useRef(false)
  const generation = useRef(0)
  const heading = useRef<HTMLHeadingElement>(null)
  const lastTerminal = useRef('')
  const invalidate = useCallback(() => { generation.current++ }, [])
  const refreshId = refreshPortfolio?.id ?? pending?.portfolioId
  const pendingMatches = !pending || !refreshPortfolio || pending.portfolioId === refreshPortfolio.id

  useEffect(() => () => invalidate(), [invalidate])
  useEffect(() => {
    const navigate = (event: MouseEvent) => {
      if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
      const anchor = event.target instanceof Element ? event.target.closest('a[href]') : null
      if (!(anchor instanceof HTMLAnchorElement) || (anchor.target && anchor.target !== '_self')) return
      const target = new URL(anchor.href, window.location.href)
      if (target.origin === location.origin && (target.pathname !== location.pathname || target.search !== location.search)) {
        leaving.current = target.pathname !== location.pathname; invalidate()
      }
    }
    const back = () => { leaving.current = location.pathname !== '/upload'; invalidate() }
    document.addEventListener('click', navigate, true)
    window.addEventListener('popstate', back)
    return () => { document.removeEventListener('click', navigate, true); window.removeEventListener('popstate', back) }
  }, [invalidate])

  const saveProgress = useCallback((next: SavedProgress) => {
    writeProgress(owner, next)
    if (leaving.current) return
    setProgress(next)
    setStep('saved')
    setRetry(false)
    setError(null)
    const target = progressUrl(next)
    if (window.location.pathname === '/upload') {
      if (window.location.pathname + window.location.search !== target) window.history.replaceState(null, '', target)
    } else router.replace(target)
  }, [owner, router])

  useEffect(() => {
    if (!owner || leaving.current) return
    let disposed = false
    const request = ++generation.current
    const restore = async () => {
      try {
        const pendingImport = readPending(owner)
        setPending(pendingImport)
        if (refreshPortfolio) return
        const fromUrl = progressFromSearch(query)
        const newImport = new URLSearchParams(query).get('new') === '1'
        const saved = fromUrl ?? (!pendingImport && !newImport ? readProgress(owner) : null)
        if (!saved?.portfolioId) {
          if (pendingImport || newImport) { setStep('file'); setProgress(null) }
          if (newImport && !pendingImport) writeProgress(owner, null)
          return
        }
        setLoading(true)
        const meta = await portfolioMgmtApi.getById(saved.portfolioId)
        const latest = saved.jobId == null ? (await uploadApi.statusV2(saved.portfolioId)).job : null
        const job = latest && (saved.revisionId == null || latest.revision_id === saved.revisionId) ? latest : null
        if (disposed || request !== generation.current) return
        const revisionId = saved.revisionId ?? job?.revision_id ?? meta.active_revision_id
        if (!revisionId) throw new Error('This portfolio has no accepted import to resume.')
        const next = { portfolioId: meta.id, revisionId, jobId: saved.jobId ?? job?.job_id ?? null }
        setCurrentRevision(meta.active_revision_id ?? null)
        saveProgress(next)
      } catch (failure) {
        if (!disposed && request === generation.current) setError(failure instanceof ApiError
          ? failure.friendlyMessage : 'Saved progress is unavailable. Check the link or choose a file.')
      } finally { if (!disposed && request === generation.current) setLoading(false) }
    }
    void restore()
    return () => { disposed = true; invalidate() }
  }, [owner, refreshPortfolio, saveProgress, invalidate, query])

  useEffect(() => { heading.current?.focus() }, [step])

  const fail = (failure: unknown) => failure instanceof ApiError ? failure.friendlyMessage
    : failure instanceof Error ? failure.message : 'The request could not be completed.'

  const chooseFile = async (chosen: File) => {
    if (working.current || !pendingMatches) return
    leaving.current = false
    working.current = true
    const request = ++generation.current
    setLoading(true); setError(null); setRetry(false); setFile(chosen); setPreview(null)
    setExpectedRevision(refreshPortfolio?.active_revision_id ?? pending?.expectedRevision ?? undefined)
    try {
      let parsed = await uploadApi.parse(chosen)
      if (pending) {
        if (parsed.source_digest !== pending.digest || chosen.name !== pending.filename) {
          throw new Error('Reselect the original file to recover the pending import, or choose Start a new import.')
        }
        parsed = await uploadApi.parse(chosen, pending.mapping)
        parsed = { ...parsed, import_command_id: pending.commandId }
      }
      if (request !== generation.current) return
      setPreview(parsed); setMapping(parsed.detected_mapping); setStep('mapping')
    } catch (failure) { if (request === generation.current) setError(fail(failure)) }
    finally { if (request === generation.current) { setLoading(false); working.current = false } }
  }

  const review = async () => {
    if (!file || working.current) return
    working.current = true
    const request = ++generation.current
    setLoading(true); setError(null)
    try {
      const parsed = await uploadApi.parse(file, pending?.mapping ?? mapping)
      if (request !== generation.current) return
      setPreview(pending ? { ...parsed, import_command_id: pending.commandId } : parsed)
      setMapping(parsed.detected_mapping); setStep('preview')
    } catch (failure) { if (request === generation.current) setError(fail(failure)) }
    finally { if (request === generation.current) { setLoading(false); working.current = false } }
  }

  const confirm = async () => {
    if (!file || !preview || working.current) return
    working.current = true
    const request = ++generation.current
    setLoading(true); setError(null); setStep('saving'); setRetry(false)
    try {
      if (refreshId !== undefined && expectedRevision === undefined) throw new Error('Reload this portfolio before refreshing it.')
      const originalMapping = pending?.mapping ?? mapping
      const envelope: PendingImport = { digest: preview.source_digest, commandId: preview.import_command_id, filename: file.name, mapping: originalMapping,
        ...(refreshId !== undefined ? { portfolioId: refreshId, expectedRevision } : {}) }
      setPending(envelope)
      setStorageWarning(!writePending(owner, envelope))
      const accepted = refreshId !== undefined
        ? await portfolioMgmtApi.refresh(refreshId, file, originalMapping, preview.source_digest, preview.import_command_id, expectedRevision)
        : await uploadApi.confirmV2(file, originalMapping, preview.source_digest, preview.import_command_id)
      if (!accepted.revision_id) throw new Error('The accepted revision could not be confirmed. Retry the same import.')
      const next = { portfolioId: accepted.portfolio_id, revisionId: accepted.revision_id, jobId: accepted.job_id ?? null }
      if (request === generation.current || readPending(owner)?.commandId === preview.import_command_id) {
        writeProgress(owner, next); settlePending(owner, preview.import_command_id)
      }
      void refreshSelection()
      if (request !== generation.current) return
      useDataModeStore.setState({ mode: 'uploaded' })
      setCurrentRevision(next.revisionId)
      setPending(value => value?.commandId === preview.import_command_id ? null : value)
      saveProgress(next)
      setFile(null); setPreview(null)
      if (onSaved) void portfolioMgmtApi.getById(next.portfolioId).then(onSaved).catch(() => {})
    } catch (failure) {
      // Acceptance may have committed before its reply was lost, even after
      // navigation. The selection provider ignores calls after its disposal.
      void refreshSelection()
      if (request === generation.current) {
        setError(fail(failure)); setRetry(true); setStep('preview')
      }
    } finally { if (request === generation.current) { setLoading(false); working.current = false } }
  }

  const reset = () => {
    if (working.current) return
    leaving.current = false
    invalidate()
    writeProgress(owner, null); writePending(owner, null)
    setFile(null); setPreview(null); setMapping({}); setProgress(null); setPending(null)
    setError(null); setRetry(false); setStorageWarning(false); setCurrentRevision(null); setStep('file')
    if (!refreshPortfolio) router.replace('/upload')
  }

  const jobChanged = useCallback((job: ApiDurableJobStatus) => {
    if (!progress || job.portfolio_id !== progress.portfolioId || job.revision_id !== progress.revisionId) return
    if (job.job_id !== progress.jobId) saveProgress({ ...progress, jobId: job.job_id })
    const terminal = String(job.job_id) + ':' + job.state
    if (isTerminalJob(job.state) && lastTerminal.current !== terminal) {
      lastTerminal.current = terminal
      void refreshSelection()
    }
  }, [progress, saveProgress, refreshSelection])

  const openPortfolio = async (path: string) => {
    if (!progress || loading) return
    leaving.current = true
    invalidate()
    setLoading(true); setError(null)
    try {
      if (activePortfolioId !== progress.portfolioId) await activate(progress.portfolioId)
      router.push(path)
    } catch (failure) { leaving.current = false; setError(fail(failure)); setLoading(false) }
  }

  const importable = (preview?.rows_valid ?? 0) + (preview?.rows_valid_with_warning ?? 0)
  const canReview = ['ticker', 'quantity', 'average_cost'].every(field => Boolean(mapping[field]))
  const title = step === 'saved' ? 'Import saved' : refreshId !== undefined ? 'Refresh portfolio' : 'Upload Portfolio'

  return <div className="mx-auto w-full max-w-3xl space-y-5">
    <header>
      <h1 ref={heading} tabIndex={-1} className="text-xl font-bold text-slate-900">{title}</h1>
      <p className="mt-2 text-sm text-slate-600">Import an INR equity or ETF CSV or single-sheet XLSX. Review the columns and rows before saving.</p>
    </header>
    <ol aria-label="Import steps" className="flex flex-wrap gap-x-5 gap-y-2 text-sm text-slate-600">
      {['Choose file', 'Map columns', 'Review data', 'Save and track'].map((label, index) => <li key={label}
        aria-current={index === ({ file:0, mapping:1, preview:2, saving:3, saved:3 } as const)[step] ? 'step' : undefined}>
        {index + 1}. {label}
      </li>)}
    </ol>
    {error && !retry && <p role="alert" className="rounded-lg bg-red-50 p-4 text-sm text-red-800">{error}</p>}
    {storageWarning && <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Keep this page open until the result is confirmed; this browser cannot save retry details.</p>}
    {pending && step === 'saved' && <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Another import response remains unconfirmed. <Link href="/upload?recover=pending" className="underline">Recover that import</Link>.</p>}
    <div className="card space-y-5 p-4 sm:p-6" aria-busy={loading}>
      {step === 'file' && <>
        {pending && <p role="status" className="rounded-md bg-amber-50 p-3 text-sm text-amber-900">
          An earlier import response was not confirmed. Reselect its original file to recover the same command safely.
          {!pendingMatches && <> <Link href="/upload?recover=pending" className="underline">Recover the earlier import</Link> before refreshing this portfolio.</>}
          {' '}<button type="button" onClick={reset} className="font-semibold underline">Start a new import</button>
        </p>}
        <UploadDropzone onFile={file => void chooseFile(file)} disabled={loading || !pendingMatches} />
        {onCancel && !pending && <button type="button" onClick={onCancel} disabled={loading} className="text-sm text-slate-700 underline">Cancel</button>}
      </>}
      {step === 'mapping' && preview && <>
        {pending && <p className="text-sm text-amber-900">The original column mapping is retained to recover the unconfirmed import. Start a new import to change it.</p>}
        <ColumnMapper columnNames={preview.column_names} mapping={mapping} ambiguous={preview.ambiguous_fields} onChange={setMapping} disabled={loading || Boolean(pending)} />
        <div className="flex flex-wrap gap-3">
          <button type="button" onClick={reset} disabled={loading} className="rounded-md border px-4 py-2 text-sm">Choose another file</button>
          <button type="button" onClick={() => void review()} disabled={loading || !canReview} className="rounded-md bg-indigo-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Preview data</button>
        </div>
      </>}
      {step === 'preview' && preview && !retry && <>
        <h2 className="text-base font-semibold text-slate-900">Review data</h2>
        <PortfolioPreviewTable rows={preview.preview_rows as Array<Record<string, unknown>>} rowCount={preview.row_count} />
        <p className="text-sm text-slate-700">{importable} of {preview.row_count} rows can be imported. {preview.rows_invalid ?? 0} rows will be skipped.</p>
        {preview.rejected_rows.length > 0 && <section aria-label="Rejected rows" className="rounded-md bg-red-50 p-3 text-sm text-red-800">
          <h3 className="font-semibold">Rows that will be skipped</h3>
          <ul>{preview.rejected_rows.slice(0,5).map(row => <li key={row.row_index}>Row {row.row_index + 2}: {row.reasons.join('; ')}</li>)}</ul>
        </section>}
        {preview.warning_rows.length > 0 && <section aria-label="Import warnings" className="rounded-md bg-amber-50 p-3 text-sm text-amber-900">
          <h3 className="font-semibold">{preview.rows_valid_with_warning} rows have warnings</h3>
          <ul>{preview.warning_rows.slice(0,5).map(row => <li key={row.row_index}>{row.ticker}: {row.warnings.join('; ')}</li>)}</ul>
        </section>}
        <p className="text-sm text-slate-600">Missing prices and enrichment stay unavailable. Saving does not invent market data.</p>
        <div className="flex flex-wrap gap-3">
          <button type="button" onClick={() => setStep('mapping')} disabled={loading} className="rounded-md border px-4 py-2 text-sm">Edit columns</button>
          <button type="button" onClick={() => void confirm()} disabled={loading || importable === 0}
            className="rounded-md bg-indigo-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
            {refreshId !== undefined ? 'Refresh' : 'Import'} {importable} holding{importable === 1 ? '' : 's'}
          </button>
        </div>
      </>}
      {retry && <ImportRetryNotice message={error ?? 'The response was unavailable.'} onRetry={() => void confirm()} onReset={reset} disabled={loading} />}
      {(loading || step === 'saving') && <p role="status" className="text-sm text-slate-600">{step === 'saving' ? 'Saving the reviewed import…' : 'Checking saved data…'}</p>}
      {step === 'saved' && progress && <>
        <p role="status" className="text-sm text-emerald-800">Your accepted import is saved. Portfolio {progress.portfolioId} · Revision {progress.revisionId}.</p>
        {currentRevision !== null && currentRevision !== progress.revisionId && <p className="text-sm text-amber-900">A newer revision is active. This page shows the saved job for the earlier revision.</p>}
        <DurableJobPanel key={[progress.portfolioId,progress.revisionId].join(':')} ownerId={owner} portfolioId={progress.portfolioId}
          revisionId={progress.revisionId} jobId={progress.jobId} onJobChange={jobChanged} />
        <div className="flex flex-wrap gap-3">
          <button type="button" disabled={loading} onClick={() => void openPortfolio('/dashboard')} className="rounded-md bg-indigo-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Go to Dashboard</button>
          <button type="button" disabled={loading} onClick={() => void openPortfolio('/holdings')} className="rounded-md border px-4 py-2 text-sm">View holdings</button>
          <button type="button" disabled={loading} onClick={reset} className="rounded-md border px-4 py-2 text-sm">Upload a different file</button>
        </div>
      </>}
    </div>
  </div>
}
