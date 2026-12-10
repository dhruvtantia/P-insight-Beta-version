'use client'

interface ImportRetryNoticeProps {
  message: string
  onRetry: () => void
  onReset: () => void
  disabled: boolean
}

export function ImportRetryNotice({ message, onRetry, onReset, disabled }: ImportRetryNoticeProps) {
  return (
    <div role="alert" className="space-y-3 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
      <p className="font-semibold">The import result could not be confirmed</p>
      <p>{message}</p>
      <p>If the response was lost, your holdings may already be saved. Retrying this same import recovers its result without creating a duplicate.</p>
      <div className="flex flex-wrap gap-3">
        <button type="button" disabled={disabled} onClick={onRetry} className="rounded-md bg-indigo-600 px-4 py-2 font-semibold text-white disabled:opacity-50">Retry same import</button>
        <button type="button" disabled={disabled} onClick={onReset} className="rounded-md border border-amber-300 px-4 py-2">Choose another file</button>
      </div>
    </div>
  )
}
