import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

// SEBI: P-Insight tracks and analyses; it must not tell users to buy, sell, trim or add.
const files = [
  'src/components/risk/RiskInsightsPanel.tsx',
  'src/components/risk/RiskSnapshotCard.tsx',
  'src/lib/advisor.ts',
  'src/components/advisor/PortfolioAdvisorPanel.tsx',
]
const banned = [/consider (trimming|adding|spreading|a partial|whether to lock)/i, /would reduce (correlated|correlation)/i, /should I (add|optimi[sz]e)/i, /for potential entry/i, /buying opportunity/i, /Trimming (would|and)/i]

for (const f of files) {
  test(`no buy/sell advice wording in ${f}`, () => {
    const src = readFileSync(new URL(`../${f}`, import.meta.url), 'utf8')
    for (const re of banned) assert.equal(re.test(src), false, `${f} matches ${re}`)
  })
}
