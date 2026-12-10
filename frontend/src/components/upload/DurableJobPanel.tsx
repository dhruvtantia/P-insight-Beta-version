'use client'

import React, { useCallback, useEffect, useRef, useState } from 'react'
import type { ApiDurableJobStatus } from '@/generated/api-contracts'
import { uploadApi } from '@/services/api'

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
  forJob(jobId: number): string {
    if (this.command?.jobId !== jobId) this.command = { jobId, key: crypto.randomUUID() }
    return this.command.key
  }
  settled() { this.command = null }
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

export function DurableJobPanel({ portfolioId }: { portfolioId: number }) {
  const [job, setJob] = useState<ApiDurableJobStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const acting = useRef(false)
  const [busy, setBusy] = useState(false)
  const version = useRef<object>({})
  const retryCommand = useRef(new JobRetryCommand())
  const alive = useRef(true)
  const refresh = useCallback(async () => {
    if (acting.current) return
    const requestVersion = version.current
    try {
      const response = await uploadApi.statusV2(portfolioId)
      if (!alive.current || requestVersion !== version.current) return
      setJob(response.job ?? null)
      setLoaded(true)
      setError(null)
    } catch {
      if (alive.current && requestVersion === version.current) setError('Status is unavailable. Your import is saved; check again shortly.')
    }
  }, [portfolioId])
  useEffect(() => {
    alive.current = true
    version.current = {}
    setJob(null)
    setLoaded(false)
    setBusy(false)
    acting.current = false
    setError(null)
    let timer: ReturnType<typeof setTimeout>
    let disposed = false
    const poll = async () => {
      await refresh()
      if (!disposed) timer = setTimeout(poll, 2000)
    }
    void poll()
    return () => { disposed = true; alive.current = false; version.current = {}; clearTimeout(timer) }
  }, [refresh])
  const action = async (kind: 'cancel' | 'retry') => {
    if (!job || acting.current) return
    acting.current = true
    version.current = {}
    const requestVersion = version.current
    setBusy(true)
    try {
      const next = kind === 'cancel' ? await uploadApi.cancelJob(job.job_id)
        : await uploadApi.retryJob(job.job_id, retryCommand.current.forJob(job.job_id))
      if (alive.current && requestVersion === version.current) {
        setJob(next)
        setError(null)
        retryCommand.current.settled()
      }
    } catch {
      if (alive.current && requestVersion === version.current) setError('Response unavailable. Check status or repeat the same action safely.')
    } finally {
      if (alive.current && requestVersion === version.current) { acting.current = false; setBusy(false) }
    }
  }
  return <div className="w-full">
    {job ? <JobProgress job={job} busy={busy} onCancel={() => void action('cancel')} onRetry={() => void action('retry')} />
      : <p className="text-sm text-slate-500">{loaded ? 'Enrichment has not been started. Your imported holdings are available.' : 'Checking enrichment status…'}</p>}
    {error && <p role="alert" className="mt-2 text-sm text-amber-700">{error} <button type="button" onClick={() => void refresh()}>Check status</button></p>}
    {job && terminal.has(job.state) && <p className="mt-1 text-xs text-slate-500">Progress is saved and survives a server restart.</p>}
  </div>
}
