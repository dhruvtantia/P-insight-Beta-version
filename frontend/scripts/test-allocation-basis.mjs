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

// Load production TypeScript without adding a test framework (same approach as test-upload-asset-class.mjs).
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

const { allocationBasis, costWeightedHoldings, costSectorAllocation, COST_BASIS_LABEL } =
  load('src/lib/costAllocation.ts')
const { buildDashboardView } = load('src/lib/dashboardView.ts')

const h = (ticker, cost, sector = 'Technology') => ({
  ticker, name: ticker, quantity: 1, average_cost: cost, cost_basis: cost,
  cost_basis_exact: String(cost), sector,
})

test('allocation basis is cost only when backend says allocation unavailable', () => {
  assert.equal(allocationBasis({ allocation_available: false }), 'cost')
  assert.equal(allocationBasis({ allocation_available: true }), 'market')
  assert.equal(allocationBasis(null), 'market')
})

test('cost weights split 200 and 400 as 33.3333 and 66.6667', () => {
  const rows = costWeightedHoldings([h('TCS', 200), h('INFY', 400)])
  assert.deepEqual(rows.map(r => r.ticker), ['INFY', 'TCS'])
  assert.deepEqual(rows.map(r => r.weight), [66.6667, 33.3333])
  assert.equal(rows.reduce((s, r) => s + r.weight, 0), 100)
  assert.equal(rows[0].market_value, 400)
  assert.equal(rows[0].market_value_uses_fallback, true)
})

test('sector allocation merges by sector and labels blanks Unclassified', () => {
  const rows = costSectorAllocation([h('TCS', 200), h('INFY', 400), h('XYZ', 600, '  ')])
  assert.deepEqual(rows.map(r => [r.sector, r.weight_pct, r.value]), [
    ['Technology', 50, 600], ['Unclassified', 50, 600],
  ])
  assert.equal(rows[0].num_holdings, 2)
  assert.equal(rows[0].allocation_available, true)
})

test('holdings without usable cost are excluded without NaN', () => {
  const bad = [h('A', 0), { ...h('B', 5), cost_basis: null }]
  assert.deepEqual(costWeightedHoldings(bad), [])
  assert.deepEqual(costSectorAllocation(bad), [])
})

test('empty input returns empty arrays and the label is stable', () => {
  assert.deepEqual(costWeightedHoldings([]), [])
  assert.deepEqual(costSectorAllocation([]), [])
  assert.equal(COST_BASIS_LABEL, 'By cost: prices not available yet')
})

test('view uses cost basis and labels it when prices are unavailable', () => {
  const holdings = [h('TCS', 200), h('INFY', 400), h('HDFCBANK', 400, 'Financials')]
  const view = buildDashboardView({ holdings, sectors: [], summary: { allocation_available: false } })
  assert.equal(view.basis, 'cost')
  assert.equal(view.note, COST_BASIS_LABEL)
  assert.equal(view.sectors.length, 2)
  assert.equal(Math.round(view.riskSnapshot.hhi * 100) / 100, 0.36)
  assert.equal(Math.round(view.riskSnapshot.top3_weight), 100)
})

test('view passes market data through unchanged when partially priced', () => {
  const holdings = [h('TCS', 200)]
  const sectors = [{ sector: 'Technology', value: 1, weight_pct: 100, num_holdings: 1 }]
  const view = buildDashboardView({
    holdings, sectors, summary: { allocation_available: true, valuation_complete: false },
  })
  assert.equal(view.basis, 'market')
  assert.equal(view.holdings, holdings)
  assert.equal(view.sectors, sectors)
  assert.equal(view.note, null)
})

test('view for zero holdings has no snapshot', () => {
  const view = buildDashboardView({ holdings: [], sectors: [], summary: { allocation_available: false } })
  assert.equal(view.riskSnapshot, null)
  assert.deepEqual(view.holdings, [])
  assert.deepEqual(view.sectors, [])
})

test('cost view keeps every holding in the table, including ones without a usable cost', () => {
  const noCost = { ...h('USDSTOCK', 5), cost_basis: null }
  const view = buildDashboardView({
    holdings: [h('TCS', 200), noCost], sectors: [], summary: { allocation_available: false },
  })
  assert.deepEqual(view.tableHoldings.map(r => r.ticker).sort(), ['TCS', 'USDSTOCK'])
  assert.equal(view.tableHoldings.find(r => r.ticker === 'TCS').weight, 100)
  assert.equal(view.tableHoldings.find(r => r.ticker === 'USDSTOCK').weight ?? null, null)
})

test('blank sectors are labelled Unclassified in the table so the sector filter matches the chart', () => {
  const view = buildDashboardView({
    holdings: [h('TCS', 200), h('XYZ', 200, ' ')], sectors: [], summary: { allocation_available: false },
  })
  assert.ok(view.sectors.some(s => s.sector === 'Unclassified'))
  assert.equal(view.tableHoldings.find(r => r.ticker === 'XYZ').sector, 'Unclassified')
})

test('market view passes the table holdings through unchanged', () => {
  const holdings = [h('TCS', 200)]
  const view = buildDashboardView({ holdings, sectors: [], summary: { allocation_available: true } })
  assert.equal(view.tableHoldings, holdings)
})
