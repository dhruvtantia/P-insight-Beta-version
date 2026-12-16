/**
 * What the landing page asks the visitor to do next.
 * Broker linking is a placeholder until the broker flow ships, so brokerLinked is
 * always false in the app today; the states are here so the page does not change later.
 */
export interface LandingInput {
  authLoading: boolean
  signedIn: boolean
  brokerLinked: boolean
}

export type LandingStep = 'checking' | 'create-account' | 'link-broker' | 'open-dashboard'

export interface LandingState {
  step: LandingStep
  account: 'checking' | 'signed-out' | 'signed-in'
  broker: 'unknown' | 'not-linked' | 'linked'
}

export function landingState({ authLoading, signedIn, brokerLinked }: LandingInput): LandingState {
  if (authLoading) return { step: 'checking', account: 'checking', broker: 'unknown' }
  if (!signedIn) return { step: 'create-account', account: 'signed-out', broker: 'unknown' }
  if (!brokerLinked) return { step: 'link-broker', account: 'signed-in', broker: 'not-linked' }
  return { step: 'open-dashboard', account: 'signed-in', broker: 'linked' }
}
