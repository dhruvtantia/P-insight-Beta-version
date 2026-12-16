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
  if (!fs.existsSync(filename)) filename += fs.existsSync(filename + '.ts') ? '.ts' : '.tsx'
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

const { NAV_GROUPS, UTILITY_ROUTES, findNavItem, routeAvailability, visibleNavGroups } = load('src/lib/navCatalog.ts')

const features = (overrides = {}) => new Map(
  ['portfolio_core', 'upload_import', 'watchlist', 'risk_quant', 'fundamentals', 'history', 'market_data', 'news', 'advisor']
    .map(id => [id, { feature_id: id, status: 'enabled', reason: null, ...(overrides[id] ?? {}) }]),
)
const ok = { loading: false, error: null, stale: false }
const allItems = () => NAV_GROUPS.flatMap(g => g.items)

test('every catalogue href has a page file', () => {
  for (const item of [...allItems(), ...UTILITY_ROUTES]) {
    assert.ok(fs.existsSync(path.join(root, 'src/app', item.href, 'page.tsx')), item.href)
  }
})

test('catalogue keeps the July order and the Codex allocation page', () => {
  assert.deepEqual(NAV_GROUPS.map(g => g.label), ['Core', 'Secondary'])
  assert.deepEqual(NAV_GROUPS[0].items.map(i => i.label),
    ['Market', 'Dashboard', 'Holdings', 'Allocation', 'Fundamentals', 'Risk', 'Changes'])
  assert.deepEqual(NAV_GROUPS[1].items.map(i => i.label),
    ['Simulate', 'Optimize', 'Peers', 'News', 'Watchlist', 'My Portfolios', 'Upload', 'Advisor'])
})

test('hidden-by-design features never appear', () => {
  const hidden = ['broker_sync', 'screener', 'ai_chat', 'legacy_frontier']
  for (const item of allItems()) assert.ok(!hidden.includes(item.feature), item.href)
  for (const href of ['/brokers', '/screener', '/ai-chat', '/frontier', '/debug']) {
    assert.equal(findNavItem(href), undefined, href)
    assert.equal(routeAvailability(href, features(), ok).state, 'unavailable', href)
  }
})

test('degraded is available, disabled is not and carries the feature reason', () => {
  assert.equal(routeAvailability('/risk', features({ risk_quant: { status: 'degraded' } }), ok).state, 'available')
  const blocked = routeAvailability('/risk', features({ risk_quant: { status: 'disabled', reason: 'Quant is off' } }), ok)
  assert.deepEqual(blocked, { state: 'unavailable', reason: 'Quant is off' })
})

test('unknown path is unavailable', () => {
  assert.equal(routeAvailability('/does-not-exist', features(), ok).state, 'unavailable')
})

test('account is a titled utility route', () => {
  assert.equal(findNavItem('/account').label, 'Account and privacy')
})

test('registry error, stale or loading blocks pages, and visibleNavGroups still filters', () => {
  assert.equal(routeAvailability('/dashboard', features(), { ...ok, error: 'x' }).state, 'unavailable')
  assert.equal(routeAvailability('/dashboard', features(), { ...ok, stale: true }).state, 'unavailable')
  assert.deepEqual(routeAvailability('/dashboard', features(), { ...ok, loading: true }),
    { state: 'unavailable', reason: 'Checking availability' })
  const shown = visibleNavGroups(features({ news: { status: 'disabled' }, advisor: { status: 'unavailable' } }))
    .flatMap(g => g.items.map(i => i.label))
  assert.ok(!shown.includes('News') && !shown.includes('Advisor') && shown.includes('Risk'))
  const none = visibleNavGroups(new Map())
  assert.deepEqual(none, [])
})

test('nested paths resolve to their parent item', () => {
  assert.equal(findNavItem('/portfolios/3').label, 'My Portfolios')
  assert.equal(findNavItem('/portfoliosx'), undefined)
})
