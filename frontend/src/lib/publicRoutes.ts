/** Pages reachable without a session. Everything else needs a signed-in user. */
const PUBLIC_PATHS = new Set(['/', '/login', '/signup', '/recover'])

export function isPublicPath(pathname: string | null | undefined): boolean {
  return !!pathname && PUBLIC_PATHS.has(pathname)
}
