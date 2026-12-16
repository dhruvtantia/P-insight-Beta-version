'use client'

import { createContext, useContext, useState, useEffect, useCallback, useRef, type ReactNode } from 'react'
import { identityApi, ApiError } from '@/services/api'
import { isSupabaseConfigured, isLocalIdentityEnabled, type Session } from '@/lib/supabaseClient'
import { sessionBoundary, SESSION_EXPIRED_EVENT } from '@/lib/sessionBoundary'
import { clearPrivateState } from '@/lib/privateState'

export interface BrowserSession {
  access_token: string
  expires_at: number
  user: { id: string; email?: string | null }
  provider: 'local' | 'provider'
}

interface AuthContextValue {
  user: BrowserSession['user'] | null
  session: BrowserSession | null
  loading: boolean
  configured: boolean
  localEnabled: boolean
  notice: string | null
  canRetrySession: boolean
  retrySession: () => void
  signIn: (email: string, password: string) => Promise<{ error: string | null }>
  signInLocal: (account: 'first' | 'second') => Promise<{ error: string | null }>
  signUp: (email: string, password: string) => Promise<{ error: string | null }>
  signOut: () => Promise<void>
}

const LOCAL_KEY = 'p-insight-local-session'
const LOGOUT_KEY = 'p-insight-signed-out'
const AuthContext = createContext<AuthContextValue | null>(null)

function markedSignedOut() {
  try { return localStorage.getItem(LOGOUT_KEY) === 'true' } catch { return false }
}
function markSignedOut(value: boolean) {
  try { if (value) localStorage.setItem(LOGOUT_KEY, 'true'); else localStorage.removeItem(LOGOUT_KEY) } catch { /* storage may be disabled */ }
}
function providerSession(session: Session | null): BrowserSession | null {
  if (!session || !session.expires_at) return null
  return { access_token: session.access_token, expires_at: session.expires_at,
    user: { id: session.user.id, email: session.user.email }, provider: 'provider' }
}
function savedLocalSession(): BrowserSession | null {
  try {
    const raw = sessionStorage.getItem(LOCAL_KEY)
    if (!raw || raw.length > 2048) return null
    const session = JSON.parse(raw) as BrowserSession
    if (session.provider !== 'local' || typeof session.access_token !== 'string'
      || session.access_token.length > 256 || typeof session.user?.id !== 'string'
      || !Number.isSafeInteger(session.expires_at) || session.expires_at <= Date.now() / 1000) return null
    return session
  } catch { return null }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<BrowserSession | null>(null)
  const [loading, setLoading] = useState(true)
  const [notice, setNotice] = useState<string | null>(null)
  const [canRetrySession, setCanRetrySession] = useState(false)
  const [restoreAttempt, setRestoreAttempt] = useState(0)
  const current = useRef<BrowserSession | null>(null)
  const intent = useRef(0)
  const signingIn = useRef(false)
  const signingOut = useRef(false)

  const publish = useCallback((next: BrowserSession | null) => {
    if (current.current?.user.id !== next?.user.id) clearPrivateState(false)
    current.current = next
    sessionBoundary.setIdentity(next?.user.id ?? null, next?.access_token ?? null)
    setSession(next)
    setLoading(false)
  }, [])
  const endSession = useCallback((message: string | null = null) => {
    intent.current++
    sessionBoundary.block()
    clearPrivateState(true, true) // sign-out also forgets per-user confirmation preferences
    markSignedOut(true)
    publish(null)
    setNotice(message)
    setCanRetrySession(false)
  }, [publish])

  useEffect(() => {
    const version = ++intent.current
    let disposed = false
    const restore = async () => {
      if (markedSignedOut()) { publish(null); return }
      try {
        const candidate = isLocalIdentityEnabled ? savedLocalSession()
          : isSupabaseConfigured ? providerSession((await identityApi.providerSession()).data.session) : null
        if (disposed || version !== intent.current) return
        if (!candidate) { publish(null); return }
        sessionBoundary.setIdentity(candidate.user.id, candidate.access_token)
        const verified = await identityApi.current()
        if (disposed || version !== intent.current) return
        if (verified.id !== candidate.user.id) throw new Error('Session identity differs')
        publish(candidate)
      } catch (failure) {
        if (!disposed && version === intent.current) {
          if (failure instanceof ApiError && failure.statusCode !== 401) {
            sessionBoundary.block()
            publish(null)
            setCanRetrySession(true)
            setNotice('Your saved session could not be verified. Check your connection and retry.')
          } else endSession('Your session has ended. Sign in again to continue.')
        }
      }
    }
    void restore()
    const subscription = isSupabaseConfigured ? identityApi.subscribe((_event, next) => {
      if (disposed || signingIn.current || signingOut.current || markedSignedOut()) return
      // Bootstrap owns INITIAL_SESSION verification. Subsequent events can
      // invalidate even an in-flight candidate that has not been published yet.
      if (_event === 'INITIAL_SESSION') return
      if (!next) { endSession(); return }
      if (current.current?.user.id === next.user.id) { publish(providerSession(next)); return }
      intent.current++
      sessionBoundary.block()
      clearPrivateState()
      publish(null)
      setLoading(true)
      setRestoreAttempt(value => value + 1)
    }).data.subscription : null
    const expired = () => endSession('Your session has ended. Sign in again to continue.')
    const storage = (event: StorageEvent) => { if (event.key === LOGOUT_KEY && event.newValue === 'true') endSession() }
    const restoredPage = () => { if (markedSignedOut() && current.current) endSession() }
    window.addEventListener(SESSION_EXPIRED_EVENT, expired)
    window.addEventListener('storage', storage)
    window.addEventListener('pageshow', restoredPage)
    return () => {
      disposed = true
      subscription?.unsubscribe()
      window.removeEventListener(SESSION_EXPIRED_EVENT, expired)
      window.removeEventListener('storage', storage)
      window.removeEventListener('pageshow', restoredPage)
    }
  }, [publish, endSession, restoreAttempt])

  useEffect(() => {
    if (!session) return
    const timer = setTimeout(() => endSession('Your session has ended. Sign in again to continue.'),
      Math.max(0, Math.min(2_147_483_647, session.expires_at * 1000 - Date.now())))
    return () => clearTimeout(timer)
  }, [session, endSession])

  const authenticate = useCallback(async (getSession: () => Promise<BrowserSession | null>) => {
    const version = ++intent.current
    signingIn.current = true
    setNotice(null)
    setCanRetrySession(false)
    try {
      const candidate = await getSession()
      if (!candidate || version !== intent.current) throw new Error('Sign-in incomplete')
      sessionBoundary.setIdentity(candidate.user.id, candidate.access_token)
      const verified = await identityApi.current()
      if (version !== intent.current || verified.id !== candidate.user.id) throw new Error('Sign-in changed')
      if (current.current?.user.id !== candidate.user.id) clearPrivateState()
      if (candidate.provider === 'local') {
        try { sessionStorage.setItem(LOCAL_KEY, JSON.stringify(candidate)) } catch { /* login works without reload persistence */ }
      }
      markSignedOut(false)
      publish(candidate)
      return { error: null }
    } catch (error) {
      if (version === intent.current) endSession()
      return { error: error instanceof ApiError ? error.friendlyMessage : 'Sign-in failed. Check your details and try again.' }
    } finally { if (version === intent.current || !current.current) signingIn.current = false }
  }, [publish, endSession])

  const signIn = useCallback(async (email: string, password: string) => {
    if (!isSupabaseConfigured) return { error: 'Sign-in is unavailable. Contact the person who invited you.' }
    return authenticate(async () => {
      const result = await identityApi.signIn(email, password)
      if (result.error) throw result.error
      return providerSession(result.data.session)
    })
  }, [authenticate])

  const signInLocal = useCallback(async (account: 'first' | 'second') => {
    if (!isLocalIdentityEnabled) return { error: 'Local sign-in is unavailable.' }
    return authenticate(async () => {
      const local = await identityApi.startLocal(account)
      return { access_token: local.access_token, expires_at: local.expires_at,
        user: { id: local.user_id, email: local.email }, provider: 'local' }
    })
  }, [authenticate])

  const signOut = useCallback(async () => {
    const previous = current.current
    signingOut.current = true
    endSession()
    const version = intent.current
    if (previous) {
      try { await identityApi.revokeSession(previous.access_token, previous.provider) }
      catch { if (version === intent.current) setNotice('Signed out on this device. Server session revocation could not be confirmed.') }
    }
    signingOut.current = false
  }, [endSession])

  return <AuthContext.Provider value={{ user: session?.user ?? null, session, loading,
    configured: isSupabaseConfigured, localEnabled: isLocalIdentityEnabled, notice, canRetrySession,
    retrySession: () => { setLoading(true); setNotice(null); setCanRetrySession(false); setRestoreAttempt(value => value + 1) }, signIn, signInLocal,
    signUp: async () => ({ error: 'Public registration is unavailable. Use your invitation.' }), signOut }}>
    {children}
  </AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used within AuthProvider')
  return context
}
