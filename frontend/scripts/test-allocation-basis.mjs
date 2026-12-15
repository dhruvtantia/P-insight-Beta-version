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
