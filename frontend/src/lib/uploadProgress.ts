export interface SavedProgress { portfolioId: number; revisionId: number; jobId: number | null }
export interface PendingImport {
  digest: string; commandId: string; filename: string; mapping: Record<string, string | null>
  portfolioId?: number; expectedRevision?: number
}

function positive(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0
}

export function validProgress(value: unknown): value is SavedProgress {
  if (!value || typeof value !== 'object') return false
  const p = value as SavedProgress
  return positive(p.portfolioId) && positive(p.revisionId) && (p.jobId === null || positive(p.jobId))
}

export function progressFromSearch(search: string): Partial<SavedProgress> | null {
  const params = new URLSearchParams(search)
  if (!['portfolio_id', 'revision_id', 'job_id'].some(key => params.has(key))) return null
  const result: Partial<SavedProgress> = {}
  for (const [field, key] of [['portfolioId', 'portfolio_id'], ['revisionId', 'revision_id'], ['jobId', 'job_id']] as const) {
    const values = params.getAll(key)
    if (values.length > 1 || (values.length && (!/^[1-9][0-9]{0,15}$/.test(values[0]) || !positive(Number(values[0]))))) throw new Error('Invalid saved progress link.')
    if (values.length) result[field] = Number(values[0])
  }
  if (!result.portfolioId) throw new Error('Invalid saved progress link.')
  return result
}

export function progressUrl(progress: SavedProgress) {
  const params = new URLSearchParams({ portfolio_id: String(progress.portfolioId), revision_id: String(progress.revisionId) })
  if (progress.jobId !== null) params.set('job_id', String(progress.jobId))
  return '/upload?' + params.toString()
}

export function readProgress(owner: string): SavedProgress | null {
  try {
    const raw = sessionStorage.getItem('p-insight-progress:' + owner)
    if (!raw || raw.length > 256) return null
    const value: unknown = JSON.parse(raw)
    return validProgress(value) ? value : null
  } catch { return null }
}

export function writeProgress(owner: string, progress: SavedProgress | null) {
  try {
    if (progress) sessionStorage.setItem('p-insight-progress:' + owner, JSON.stringify(progress))
    else sessionStorage.removeItem('p-insight-progress:' + owner)
  } catch { /* The owned URL still supports reload when storage is disabled. */ }
}

export function readPending(owner: string): PendingImport | null {
  try {
    const raw = sessionStorage.getItem('p-insight-pending:' + owner)
    if (!raw || raw.length > 8192) return null
    const p = JSON.parse(raw) as PendingImport
    if (!/^[a-f0-9]{64}$/.test(p.digest) || typeof p.commandId !== 'string' || p.commandId.length > 128
      || !p.commandId || typeof p.filename !== 'string' || p.filename.length > 255
      || !p.mapping || typeof p.mapping !== 'object' || Array.isArray(p.mapping)
      || Object.keys(p.mapping).length > 16
      || Object.entries(p.mapping).some(([key, value]) => key.length > 64 || (value !== null && (typeof value !== 'string' || value.length > 256)))
      || (p.portfolioId !== undefined && (!positive(p.portfolioId) || !positive(p.expectedRevision)))
      || (p.expectedRevision !== undefined && p.portfolioId === undefined)) return null
    return p
  } catch { return null }
}

export function writePending(owner: string, pending: PendingImport | null) {
  try {
    if (pending) sessionStorage.setItem('p-insight-pending:' + owner, JSON.stringify(pending))
    else sessionStorage.removeItem('p-insight-pending:' + owner)
    return true
  } catch { return false }
}

export function settlePending(owner: string, commandId: string) {
  if (readPending(owner)?.commandId === commandId) return writePending(owner, null)
  return false
}
