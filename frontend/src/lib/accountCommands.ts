/** A command is durable before submission; lost acknowledgements reuse it. */
export function accountCommand(owner: string, operation: string): string {
  const key = `p-insight-account-command:${owner}:${operation}`
  const saved = sessionStorage.getItem(key)
  if (saved && /^[a-f0-9-]{36}$/.test(saved)) return saved
  const command = crypto.randomUUID()
  sessionStorage.setItem(key, command)
  if (sessionStorage.getItem(key) !== command) throw new Error('Command could not be saved')
  return command
}
export function acknowledgeAccountCommand(owner: string, operation: string, command: string) {
  const key = `p-insight-account-command:${owner}:${operation}`
  if (sessionStorage.getItem(key) === command) sessionStorage.removeItem(key)
}
