'use client'

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ApiDurableJobStatus } from '@/generated/api-contracts'
import { uploadApi, ApiError } from '@/services/api'

const terminal = new Set(['succeeded', 'partial', 'failed', 'cancelled', 'superseded'])
const messages: Record<ApiDurableJobStatus['state'], string> = {
  queued: 'Enrichment is queued. Your imported holdings are available.',
  running: 'Enrichment is running. Your imported holdings remain available.',
  retrying: 'Enrichment will retry after a temporary failure.',
  succeeded: 'Enrichment completed.',
  partial: 'Enrichment finished with gaps. Unavailable data remains labelled.',
  failed: 'Enrichment stopped after its attempt limit. Your import is saved.',
  cancelled: 'Enrichment was cancelled. Your import is saved.',
  superseded: 'A newer revision replaced this work. Refresh to see its progress.',
}

// Preserve the command across uncertain responses; a fresh run gets a fresh key.
export class JobRetryCommand {
  private command: { jobId: number; key: string } | null = null
  private persistenceFailed = false
  constructor(private storageKey?: string) { this.command = this.restore() }
  private restore(): { jobId: number; key: string } | null {
    if (!this.storageKey) return null
    let raw: string | null
    try { raw = sessionStorage.getItem(this.storageKey) }
    catch { this.persistenceFailed = true; return null }
    if (!raw || raw.length > 256) return null
    try {
      const value = JSON.parse(raw)
      if (!Number.isSafeInteger(value?.jobId) || value.jobId <= 0 || typeof value.key !== 'string'
        || !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(value.key)) return null
      return { jobId: value.jobId, key: value.key }
    } catch { return null }
  }
  get storageWarning() { return Boolean(this.storageKey && this.persistenceFailed) }
  pendingFor(jobId: number) { return this.command?.jobId === jobId }
  forJob(jobId: number): string {
    const saved = this.restore()
    if (saved?.jobId === jobId) this.command = saved
    if (this.command?.jobId !== jobId) this.command = { jobId, key: crypto.randomUUID() }
    if (this.storageKey) {
      try { sessionStorage.setItem(this.storageKey, JSON.stringify(this.command)); this.persistenceFailed = false }
      catch { this.persistenceFailed = true }
    }
    return this.command.key
  }
  settled() {
    if (this.storageKey && this.restore()?.key === this.command?.key) {
      try { sessionStorage.removeItem(this.storageKey) } catch { this.persistenceFailed = true }
    }
    this.command = null
  }
}

export function JobProgress({ job, busy = false, onCancel, onRetry }: {
  job: ApiDurableJobStatus; busy?: boolean; onCancel?: () => void; onRetry?: () => void
}) {
  return <section aria-label="Enrichment job" className="w-full rounded-lg border border-slate-200 bg-slate-50 p-4 text-left text-sm">
    <p role="status" className="font-semibold">{messages[job.state]}</p>
    <p className="mt-1 text-xs text-slate-500">Run {job.run_number} · Revision {job.revision_id} · {job.attempts} stage attempts</p>
    <ul className="my-3 space-y-1 text-xs">{job.stages.map(stage => <li key={stage.name}>
      <span className="capitalize">{stage.name}</span>: {stage.state} ({stage.attempts}/{job.max_attempts} attempts)
      {stage.reason && <span> · {stage.reason.replaceAll('_', ' ')}</span>}
    </li>)}</ul>
    {job.next_attempt_at && <p className="text-xs">Next attempt: {new Date(job.next_attempt_at).toLocaleString()}</p>}
    <div className="mt-2 flex gap-4">
      {job.can_cancel && <button type="button" disabled={busy} onClick={onCancel} className="text-indigo-700 disabled:opacity-50">Cancel enrichment</button>}
      {job.can_retry && <button type="button" disabled={busy} onClick={onRetry} className="text-indigo-700 disabled:opacity-50">Retry enrichment</button>}
    </div>
  </section>
}

export function isTerminalJob(state: string) { return terminal.has(state) }
export function pollingDelay(attempt: number) { return Math.min(10_000, 1000 * 2 ** Math.min(4, Math.max(0, attempt))) }

export function DurableJobPanel({ ownerId, portfolioId, revisionId, jobId, onJobChange }: {
  ownerId: string; portfolioId: number; revisionId?: number | null; jobId?: number | null
  onJobChange?: (job: ApiDurableJobStatus) => void
}) {
  const origin = [portfolioId, revisionId ?? '', jobId ?? ''].join(':')
  const [override, setOverride] = useState<{ origin: string; jobId: number } | null>(null)
  const selectedJob = override?.origin === origin ? override.jobId : jobId
  const selection = origin + ':' + (selectedJob ?? '')
  const [saved, setSaved] = useState<{ selection: string; job: ApiDurableJobStatus | null } | null>(null)
  const job = saved?.selection === selection ? saved.job : null
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [check, setCheck] = useState(0)
  const acting = useRef(false)
  const version = useRef<object>({})
  const invalidate = useCallback(() => { version.current = {} }, [])
  const retryCommand = useMemo(() => new JobRetryCommand('p-insight-job-retry:'
    + ownerId + ':' + portfolioId + ':' + (revisionId ?? 'current')), [ownerId, portfolioId, revisionId])
  const onChange = useRef(onJobChange)
  onChange.current = onJobChange

  useEffect(() => {
    const token = {}
    version.current = token
    let disposed = false
    let timer: ReturnType<typeof setTimeout>
    let attempt = 0
    let previous = ''
    setError(null)
    setBusy(false)
    acting.current = false
    const poll = async () => {
      if (disposed || token !== version.current) return
      try {
        const response = selectedJob ? await uploadApi.job(selectedJob)
          : (await uploadApi.statusV2(portfolioId)).job ?? null
        if (disposed || token !== version.current) return
        if (response && (response.portfolio_id !== portfolioId
          || (revisionId != null && response.revision_id !== revisionId))) {
          setError('Saved progress does not match this portfolio revision.')
          return
        }
        setSaved({ selection, job: response })
        setError(null)
        if (response) onChange.current?.(response)
        if (!response || terminal.has(response.state)) return
        const signature = [response.job_id, response.state, JSON.stringify(response.stage_counts), response.attempts].join(':')
        attempt = signature === previous ? attempt + 1 : 0
        previous = signature
      } catch (failure) {
        if (disposed || token !== version.current) return
        setError('Status is unavailable. Your import is saved; check again shortly.')
        if (failure instanceof ApiError && [401, 404, 409].includes(failure.statusCode ?? 0)) return
        attempt++
      }
      if (!disposed && token === version.current) timer = setTimeout(poll, pollingDelay(attempt))
    }
    void poll()
    return () => { disposed = true; clearTimeout(timer); invalidate() }
  }, [portfolioId, revisionId, selectedJob, selection, check, invalidate])

  const action = async (kind: 'cancel' | 'retry') => {
    if (!job || acting.current) return
    acting.current = true
    const token = {}
    version.current = token
    setBusy(true)
    try {
      const next = kind === 'cancel' ? await uploadApi.cancelJob(job.job_id)
        : await uploadApi.retryJob(job.job_id, retryCommand.forJob(job.job_id))
      if (version.current !== token) return
      retryCommand.settled()
      onChange.current?.(next)
      setOverride({ origin, jobId: next.job_id })
      setSaved({ selection, job: next })
      setError(null)
    } catch {
      if (version.current === token) setError('Response unavailable. Check status or repeat the same action safely.')
    } finally {
      if (version.current === token) {
        acting.current = false
        setBusy(false)
        setCheck(value => value + 1)
      }
    }
  }

  return <div className="w-full">
    {job ? <JobProgress job={job} busy={busy} onCancel={() => void action('cancel')} onRetry={() => void action('retry')} />
      : <p role="status" className="text-sm text-slate-600">{saved?.selection === selection
        ? 'Enrichment has not been started. Your imported holdings are available.' : 'Checking enrichment status…'}</p>}
    {job && retryCommand.pendingFor(job.job_id) && <div role="status" className="mt-3 space-y-2 rounded-md bg-amber-50 p-3 text-sm text-amber-900">
      <p>The retry result is unconfirmed. Recover the same command without creating another run.</p>
      {retryCommand.storageWarning && <p>Keep this page open until confirmed; this browser cannot save retry details.</p>}
      <div className="flex flex-wrap gap-4">
        <button type="button" disabled={busy} onClick={() => void action('retry')} className="font-semibold text-indigo-700 underline disabled:opacity-50">Recover retry result</button>
        <a href={'/upload?portfolio_id=' + portfolioId} className="text-indigo-700 underline">Open latest progress</a>
      </div>
    </div>}
    {error && <p role="alert" className="mt-2 text-sm text-amber-800">{error}
      {' '}<button type="button" onClick={() => setCheck(value => value + 1)} className="underline">Check status</button>
    </p>}
    {job && terminal.has(job.state) && <p className="mt-2 text-xs text-slate-600">Progress is saved. Automatic polling has stopped.</p>}
  </div>
}
