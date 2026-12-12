/** In-memory identity generation; late requests can never cross a login boundary. */
export class SessionBoundary {
  private identity: string | null = null
  private token: string | null = null
  private generation = 0
  private requests = new Set<AbortController>()

  get accessToken() { return this.token }
  get version() { return this.generation }

  setIdentity(identity: string | null, token: string | null) {
    if (identity !== this.identity) this.block()
    this.identity = identity
    this.token = token
  }

  block() {
    this.generation++
    this.identity = null
    this.token = null
    for (const controller of this.requests) controller.abort()
    this.requests.clear()
  }

  request() {
    const controller = new AbortController()
    const version = this.generation
    this.requests.add(controller)
    return { controller, version, current: () => version === this.generation,
      release: () => this.requests.delete(controller) }
  }
}

export const sessionBoundary = new SessionBoundary()
export const SESSION_EXPIRED_EVENT = 'p-insight-session-expired'

export function expireSession(version: number, token = sessionBoundary.accessToken) {
  if (sessionBoundary.version !== version || sessionBoundary.accessToken !== token) return false
  sessionBoundary.block()
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
  return true
}
