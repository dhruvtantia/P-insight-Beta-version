'use client'
import Link from 'next/link'
import { useState, type FormEvent } from 'react'
import { useAuth } from '@/context/AuthContext'
import { identityApi } from '@/services/api'

export default function RecoveryPage() {
  const { configured, user, signOut } = useAuth()
  const [value, setValue] = useState('')
  const [message, setMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!configured || busy) return
    setBusy(true); setMessage(null)
    try {
      const result = user ? await identityApi.updatePassword(value) : await identityApi.recover(value)
      if (result.error) throw result.error
      if (user) { await signOut(); setMessage('Password updated. Sign in again.'); setValue('') }
      else setMessage('If this address is eligible, the provider will send recovery instructions.')
    } catch { setMessage('Recovery could not be confirmed. Try again or contact the person who invited you.') }
    finally { setBusy(false) }
  }
  return <main className="mx-auto max-w-md space-y-4 px-4 py-12 text-slate-900">
    <h1 className="text-2xl font-semibold">Account recovery</h1>
    {!configured ? <p role="status">Password recovery is unavailable until an approved identity provider is enabled. Local synthetic accounts have no password.</p>
      : <form onSubmit={event => void submit(event)} className="space-y-4">
        <p>{user ? 'Choose a new password for your verified account.' : 'Request recovery instructions from your identity provider.'}</p>
        <label className="block">{user ? 'New password' : 'Email'}<input type={user ? 'password' : 'email'} required minLength={user ? 12 : undefined} autoComplete={user ? 'new-password' : 'email'} value={value} onChange={event => setValue(event.target.value)} className="mt-2 w-full rounded-md border border-slate-400 p-2" /></label>
        <button type="submit" disabled={busy} className="rounded-md bg-indigo-700 px-4 py-2 font-semibold text-white disabled:opacity-60">{user ? 'Update password' : 'Request recovery instructions'}</button>
      </form>}
    {message && <p role="status">{message}</p>}
    <Link href="/login" className="block font-semibold text-indigo-700 underline">Return to login</Link>
    {user && <Link href="/account" className="block font-semibold text-indigo-700 underline">Account and privacy</Link>}
  </main>
}
