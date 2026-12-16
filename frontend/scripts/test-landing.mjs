import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { test } from 'node:test'

const root = fileURLToPath(new URL('..', import.meta.url))
const require = createRequire(path.join(root, 'package.json'))
const ts = require('typescript')
const cache = new Map()

function load(relative) {
  let filename = path.join(root, relative)
  if (!fs.existsSync(filename)) filename += '.ts'
  if (cache.has(filename)) return cache.get(filename).exports
  const mod = { exports: {} }
  cache.set(filename, mod)
  const output = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, esModuleInterop: true },
  }).outputText
  const local = createRequire(filename)
  vm.runInThisContext('(function(require,module,exports){' + output + '\n})', { filename })(
    name => (name.startsWith('@/') ? load('src/' + name.slice(2)) : local(name)), mod, mod.exports,
  )
  return mod.exports
}

const { isPublicPath } = load('src/lib/publicRoutes.ts')
const { buildMarketStrip, STRIP_INSTRUMENTS, formatChangePct } = load('src/lib/marketStrip.ts')
const { landingState } = load('src/lib/landingState.ts')
const { sampleHealth } = load('src/lib/sampleHealth.ts')
const { METRIC_TOOLTIPS } = load('src/constants/index.ts')

test('public paths are exactly the landing and auth pages', () => {
  for (const p of ['/', '/login', '/signup', '/recover']) assert.equal(isPublicPath(p), true, p)
  for (const p of ['/dashboard', '/market', '/account', '/holdings/x', '/login/extra', '', null, undefined]) assert.equal(isPublicPath(p), false, String(p))
})

test('without a feed every instrument is unavailable and no number is shown', () => {
  for (const input of [null, undefined, {}]) {
    const strip = buildMarketStrip(input)
    assert.equal(strip.status, 'unavailable')
    assert.equal(strip.items.length, STRIP_INSTRUMENTS.length)
    assert.ok(strip.items.every(i => i.state === 'unavailable' && !('value' in i)))
    assert.match(strip.notice, /not connected/i)
  }
})

test('a snapshot drops in: ready, partial, and bad quotes stay unavailable', () => {
  const asOf = '2026-12-15T10:00:00Z'
  const full = Object.fromEntries(STRIP_INSTRUMENTS.map(i => [i.id, { value: 1234.5, changePct: -0.456, asOf }]))
  assert.equal(buildMarketStrip(full).status, 'ready')
  const nifty = buildMarketStrip(full).items[0]
  assert.equal(nifty.value, '1,234.50')
  assert.equal(nifty.changeText, '−0.46%')
  assert.equal(nifty.direction, 'down')
  const partial = buildMarketStrip({ nifty50: full.nifty50, sensex: { value: NaN, changePct: 1, asOf }, gold: { value: 5, changePct: 1, asOf: 'nope' } })
  assert.equal(partial.status, 'partial')
  assert.deepEqual(partial.items.filter(i => i.state === 'ready').map(i => i.id), ['nifty50'])
})

test('rupee and dollar units are formatted in Indian grouping', () => {
  const asOf = '2026-12-15T10:00:00Z'
  const strip = buildMarketStrip({ gold: { value: 7512345.6, changePct: 0, asOf }, crude: { value: 71.2, changePct: 0.1, asOf } })
  assert.equal(strip.items.find(i => i.id === 'gold').value, '₹75,12,345.60')
  assert.equal(strip.items.find(i => i.id === 'crude').value, '$71.20')
  assert.deepEqual(formatChangePct(0.001), { text: '0.00%', direction: 'flat' })
})

test('landing state picks the next step', () => {
  assert.equal(landingState({ authLoading: true, signedIn: false, brokerLinked: false }).step, 'checking')
  assert.equal(landingState({ authLoading: false, signedIn: false, brokerLinked: false }).step, 'create-account')
  assert.equal(landingState({ authLoading: false, signedIn: true, brokerLinked: false }).step, 'link-broker')
  assert.equal(landingState({ authLoading: false, signedIn: true, brokerLinked: true }).step, 'open-dashboard')
})

test('sample health is internally consistent and every metric has a tooltip', () => {
  const { snapshot, top5 } = sampleHealth()
  assert.equal(top5.length, 5)
  assert.ok(Math.abs(top5.reduce((s, h) => s + h.weight, 0) - snapshot.top5_weight) < 0.01)
  assert.ok(snapshot.hhi > 0 && snapshot.hhi < 1)
  assert.ok(snapshot.diversification_score >= 0 && snapshot.diversification_score <= 100)
  for (const key of ['hhi', 'diversification_score', 'concentration', 'top_holdings', 'effective_n', ...STRIP_INSTRUMENTS.map(i => i.tooltip), 'strip_day_change'])
    assert.ok(METRIC_TOOLTIPS[key], 'missing tooltip ' + key)
})

test('landing copy has no buy/sell recommendation wording', () => {
  const dir = path.join(root, 'src/components/landing')
  const files = fs.existsSync(dir) ? fs.readdirSync(dir).map(f => fs.readFileSync(path.join(dir, f), 'utf8')) : []
  files.push(fs.readFileSync(path.join(root, 'src/lib/sampleHealth.ts'), 'utf8'))
  for (const text of files) assert.doesNotMatch(text, /\b(buy now|sell now|we recommend|should (buy|sell)|top picks?|guaranteed)\b/i)
})
