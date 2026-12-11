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
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const cache = new Map()

// Render the production TSX and utilities without adding a browser/test framework.
function load(relative) {
  let filename = path.join(root, relative)
  if (!fs.existsSync(filename)) filename += fs.existsSync(filename + '.ts') ? '.ts' : '.tsx'
  if (fs.existsSync(filename) && fs.statSync(filename).isDirectory()) filename = path.join(filename, 'index.ts')
  if (cache.has(filename)) return cache.get(filename).exports
  const testModule = { exports: {} }
  cache.set(filename, testModule)
  const output = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020,
      jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
    },
  }).outputText
  const local = createRequire(filename)
  vm.runInThisContext('(function(require,module,exports){' + output + '\n})', { filename })(
    name => name === 'next/navigation' ? { useRouter: () => ({ push() {} }) }
      : name === '@/lib/supabaseClient' ? { getAccessToken: async () => null }
      : name.startsWith('@/') ? load('src/' + name.slice(2)) : local(name), testModule, testModule.exports,
  )
  return testModule.exports
}

const { PortfolioPreviewTable } = load('src/components/upload/PortfolioPreviewTable.tsx')
const { ColumnMapper } = load('src/components/upload/ColumnMapper.tsx')
const { UploadDropzone } = load('src/components/upload/UploadDropzone.tsx')
const { ImportRetryNotice } = load('src/components/upload/ImportRetryNotice.tsx')

for (const assetClass of ['ETF', 'Equity']) {
  test(`review table displays the server-declared ${assetClass}`, () => {
    const markup = renderToStaticMarkup(React.createElement(PortfolioPreviewTable, {
      rows: [{ ticker: 'SYNTH', name: 'Synthetic', quantity: 3, average_cost: 100, asset_class: assetClass }],
      rowCount: 1,
    }))
    assert.match(markup, />Asset Class<\/th>/)
    assert.match(markup, new RegExp(`<td[^>]*>${assetClass}<\\/td>`))
  })
}

test('mapping review exposes class selection and the default assumption', () => {
  const markup = renderToStaticMarkup(React.createElement(ColumnMapper, {
    columnNames: ['Ticker', 'Name', 'Qty', 'Avg Cost', 'Asset Class'],
    mapping: { ticker: 'Ticker', name: 'Name', quantity: 'Qty', average_cost: 'Avg Cost', asset_class: 'Asset Class' },
    ambiguous: [], onChange: () => {},
  }))
  assert.match(markup, /blank\/absent declarations default to Equity/)
  assert.match(markup, /<option value="Asset Class" selected="">Asset Class<\/option>/)
  assert.match(markup, /Purchase Date/)
  assert.match(markup, /Industry/)
  assert.match(markup, /Notes/)
  assert.equal((markup.match(/>required<\/span>/g) ?? []).length, 3)
})

test('file picker explains the supported values and numeric policy', () => {
  const markup = renderToStaticMarkup(React.createElement(UploadDropzone, { onFile: () => {} }))
  assert.match(markup, /INR equities and ETFs only/)
  assert.match(markup, /without formulas/)
  assert.match(markup, /rejected without rounding/)
})

test('uncertain confirmation offers recovery with the same import', () => {
  const markup = renderToStaticMarkup(React.createElement(ImportRetryNotice, {
    message: 'Synthetic lost response', onRetry: () => {}, onReset: () => {}, disabled: false,
  }))
  assert.match(markup, /Retry same import/)
  assert.match(markup, /without creating a duplicate/)
  assert.match(markup, /Choose another file/)
})

test('upload and refresh retries preserve the caller-provided command envelope', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, body: options.body })
    return { ok: true, json: async () => ({ success: true }) }
  })
  const { uploadApi, portfolioMgmtApi, portfolioApi } = load('src/services/api.ts')
  const file = new File(['ticker,quantity,average_cost\nSYNTH,3,100\n'], 'synthetic.csv')
  const mapping = { ticker: 'ticker', quantity: 'quantity', average_cost: 'average_cost' }
  for (let retry = 0; retry < 2; retry++) {
    await uploadApi.confirmV2(file, mapping, 'a'.repeat(64), 'synthetic-create')
    await portfolioMgmtApi.refresh(7, file, mapping, 'a'.repeat(64), 'synthetic-refresh', 4)
    await portfolioApi.uploadPortfolio(file, 'a'.repeat(64), 'synthetic-compat')
  }
  assert.equal(calls.length, 6)
  for (let index = 0; index < 3; index++) {
    for (const field of ['source_digest', 'import_command_id', 'column_mapping', 'expected_revision_id']) {
      assert.equal(calls[index].body.get(field), calls[index + 3].body.get(field))
    }
  }
  assert.equal(calls[1].body.get('expected_revision_id'), '4')
})

test('request-validation errors identify the field without echoing raw input', async t => {
  t.mock.method(globalThis, 'fetch', async () => ({
    ok: false, status: 422, json: async () => ({ detail: [
      { loc: ['body', 'expected_revision_id'], msg: 'Invalid upload request field.', input: 'private-'.repeat(10000) },
    ] }),
  }))
  const { uploadApi } = load('src/services/api.ts')
  await assert.rejects(uploadApi.confirmV2(new File(['synthetic'], 'synthetic.csv'), {}, 'a'.repeat(64), 'synthetic'), error => {
    assert.match(error.message, /expected_revision_id/)
    assert.doesNotMatch(error.message, /private-/)
    assert.ok(error.message.length < 500)
    return true
  })
})

const { JobProgress, JobRetryCommand } = load('src/components/upload/DurableJobPanel.tsx')

for (const state of ['queued', 'running', 'retrying', 'succeeded', 'partial', 'failed', 'cancelled', 'superseded']) {
  test(`durable job ${state} renders honest progress and allowed controls`, () => {
    const canCancel = ['queued', 'running', 'retrying'].includes(state)
    const canRetry = ['partial', 'failed', 'cancelled'].includes(state)
    const markup = renderToStaticMarkup(React.createElement(JobProgress, { job: {
      job_id: 7, revision_id: 9, run_number: 1, state, attempts: 2, max_attempts: 3,
      can_cancel: canCancel, can_retry: canRetry,
      stages: [{ name: 'enrichment', state, attempts: 2, reason: state === 'partial' ? 'provider_disabled' : null }],
    } }))
    assert.match(markup, /role="status"/)
    assert.match(markup, /Revision 9/)
    assert.equal(markup.includes('Cancel enrichment'), canCancel)
    assert.equal(markup.includes('Retry enrichment'), canRetry)
    if (state !== 'succeeded') assert.doesNotMatch(markup, />Enrichment completed\.</)
    if (state === 'partial') assert.match(markup, /provider disabled/)
  })
}

test('uncertain durable retries preserve one command until acknowledged', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push({ url, options })
    if (calls.length === 1) throw new TypeError('synthetic lost response')
    return { ok: true, json: async () => ({ job_id: 8 }) }
  })
  const { uploadApi } = load('src/services/api.ts')
  const command = new JobRetryCommand()
  const key = command.forJob(7)
  await assert.rejects(uploadApi.retryJob(7, key))
  await uploadApi.retryJob(7, command.forJob(7))
  assert.equal(calls[0].options.body, calls[1].options.body)
  assert.deepEqual(JSON.parse(calls[1].options.body), { command_id: key })
  assert.match(calls[1].url, /\/upload\/jobs\/7\/retry$/)
  command.settled()
  assert.notEqual(command.forJob(7), key)
  assert.notEqual(command.forJob(8), command.forJob(7))
  await uploadApi.cancelJob(8)
  assert.match(calls[2].url, /\/upload\/jobs\/8\/cancel$/)
  assert.equal(calls[2].options.method, 'POST')
})

const { PriceObservation } = load('src/components/portfolio/PriceObservation.tsx')
const { PortfolioSummaryCards } = load('src/components/modules/PortfolioSummaryCards.tsx')
const { formatCurrency, formatPct } = load('src/constants/index.ts')
for (const quality of ['missing', 'provider_failed', 'unsupported', 'unknown', 'stale', 'uploaded_current_price', 'synthetic']) {
  test(`normalized price ${quality} preserves status and provenance`, () => {
    const valued = ['stale', 'uploaded_current_price', 'synthetic'].includes(quality)
    const markup = renderToStaticMarkup(React.createElement(PriceObservation, { observation: {
      ticker: 'TCS', kind: 'price', metric: 'close', value: valued ? 120 : null,
      quality, source: quality === 'uploaded_current_price' ? 'uploaded' : 'local_fixture',
      currency: valued ? 'INR' : null, unit: 'INR/share', as_of: valued ? '2024-04-16T12:00:00Z' : null,
      timestamp_kind: quality === 'uploaded_current_price' ? 'recorded' : 'market',
    } }))
    assert.match(markup, new RegExp(quality.replaceAll('_', ' ')))
    assert.match(markup, /INR\/share/)
    assert.match(markup, valued ? /2024-04-16T12:00:00.000Z/ : /Timestamp unavailable/)
    if (!valued) assert.doesNotMatch(markup, /₹0/)
    if (quality === 'uploaded_current_price') assert.match(markup, /Recorded/)
  })
}

test('missing totals render unavailable while partial totals declare coverage', () => {
  assert.equal(formatCurrency(null), '—')
  assert.equal(formatPct(null), '—')
  const markup = renderToStaticMarkup(React.createElement(PortfolioSummaryCards, { summary: {
    total_value: 240, total_cost: 300, total_pnl: null, total_pnl_pct: null,
    valuation_complete: false, num_holdings: 2, priced_holdings: 1, coverage_pct: 50,
  } }))
  assert.match(markup, /Available Value \(partial\)/)
  assert.match(markup, /1\/2 holdings priced · 50% coverage/)
  assert.match(markup, /Unavailable until all holdings have usable prices/)
  assert.doesNotMatch(markup, /▼ Loss/)
})


const { formatExactMoney, sumExactMoney, compareExactMoney, formatPositionPercent } = load('src/lib/valuation.ts')
const { HoldingsTable } = load('src/components/modules/HoldingsTable.tsx')
const { SectorBreakdown } = load('src/components/modules/SectorBreakdown.tsx')
for (const [amount, displayed] of [
  ['0.01', '₹0.01'], ['-0.01', '-₹0.01'], ['1234567.89', '₹12,34,567.89'],
  ['999999999999999999999.99', '₹99,99,99,99,99,99,99,99,99,999.99'],
]) {
  test(`exact position money preserves ${amount}`, () => assert.equal(formatExactMoney(amount), displayed))
}

test('exact totals preserve paise and distinguish missing from zero', () => {
  assert.equal(sumExactMoney(['999999999999999999999.99', '0.01']), '1000000000000000000000.00')
  assert.equal(sumExactMoney([null, null]), null)
  assert.equal(sumExactMoney(['0.00', null]), '0.00')
  assert.equal(sumExactMoney(['1.01', null], true), null)
  assert.equal(sumExactMoney(['-1.01', '1.00']), '-0.01')
  for (const value of ['NaN', 'Infinity', '1.2', '1e99', '1.00x']) assert.equal(formatExactMoney(value), '—')
})

const ledgerHoldings = [
  { ticker: 'AAA', name: 'AAA', sector: 'Technology', quantity: 1.005, quantity_exact: '1.005', average_cost: 1, currency: 'INR', market_value: 2.01, market_value_exact: '2.01', pnl: 1, pnl_exact: '1.00', weight: 66.5563 },
  { ticker: 'BBB', name: 'BBB', sector: 'Financial Services', quantity: 1.005, quantity_exact: '1.005', average_cost: 1, currency: 'INR', market_value: 1.01, market_value_exact: '1.01', pnl: 0, pnl_exact: '0.00', weight: 33.4437 },
]

test('summary and holding rows display the same paise ledger without integer rounding', () => {
  const summary = renderToStaticMarkup(React.createElement(PortfolioSummaryCards, { summary: {
    total_value: 3.02, total_value_exact: '3.02', total_cost: 2.02, total_cost_exact: '2.02',
    total_pnl: 1, total_pnl_exact: '1.00', total_pnl_pct: 49.505, num_holdings: 2,
    valuation_complete: true, priced_holdings: 2, coverage_pct: 100,
  } }))
  const table = renderToStaticMarkup(React.createElement(HoldingsTable, { holdings: ledgerHoldings }))
  assert.match(summary, /₹3.02/)
  assert.match(table, /₹2.01/)
  assert.match(table, /₹1.01/)
  assert.match(table, /₹3.02/)
  assert.match(table, /100.0000%/)
})

test('filtered and limited footer counts and sums only the displayed holdings', () => {
  const table = renderToStaticMarkup(React.createElement(HoldingsTable, { holdings: ledgerHoldings, limit: 1 }))
  assert.match(table, /Displayed · 1 holdings · 1 priced/)
  assert.match(table, /66.5563%/)
  assert.doesNotMatch(table, /₹3.02/)
})

test('all-unpriced footer cannot invent zero value P&L or complete allocation', () => {
  const holdings = ledgerHoldings.map(h => ({ ...h, market_value: null, market_value_exact: null, pnl: null, pnl_exact: null, weight: null }))
  const table = renderToStaticMarkup(React.createElement(HoldingsTable, { holdings }))
  const footer = table.slice(table.indexOf('<tfoot>'))
  assert.match(footer, /0 priced/)
  assert.doesNotMatch(footer, /₹0|100%|100.0000%/)
})

test('partial sector display identifies the available-value denominator and exact value', () => {
  const markup = renderToStaticMarkup(React.createElement(SectorBreakdown, { sectors: [{
    sector: 'Technology', value: 2.01, value_exact: '2.01', weight_pct: 100, num_holdings: 2,
    valuation_complete: false, priced_holdings: 1, missing_holdings: 1,
  }] }))
  assert.match(markup, /Sector Allocation \(available prices\)/)
  assert.match(markup, /holdings without usable prices are excluded/)
  assert.match(markup, /₹2.01/)
})

test('all core transport reads can pin portfolio revision and observation identity', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async url => {
    calls.push(url)
    return { ok: true, json: async () => ({}) }
  })
  const { portfolioApi } = load('src/services/api.ts')
  for (const method of ['getPortfolioFull', 'getHoldings', 'getSummary', 'getSectorAllocation']) {
    await portfolioApi[method]('uploaded', { portfolioId: 17, revisionId: 31, expectedReadToken: 'a'.repeat(64) })
  }
  for (const call of calls) {
    const url = new URL(call)
    assert.equal(url.searchParams.get('portfolio_id'), '17')
    assert.equal(url.searchParams.get('revision_id'), '31')
    assert.equal(url.searchParams.get('expected_read_token'), 'a'.repeat(64))
  }
})


test('sorting and percentage display preserve exact decimal significance', () => {
  assert.equal(compareExactMoney('999999999999999999999.99', '999999999999999999999.98'), 1)
  assert.equal(compareExactMoney(null, '0.00'), -1)
  assert.equal(formatPositionPercent('999999999999999.1234'), '+99,99,99,99,99,99,999.1234%')
  assert.equal(formatPositionPercent('-0.0001'), '-0.0001%')
  assert.equal(formatPositionPercent(null), '—')
})


const { SincePurchasePanel } = load('src/components/portfolio/SincePurchasePanel.tsx')
const sincePurchase = {
  portfolio_id: 7, holdings: [{ ticker: 'TINY', name: 'Tiny', quantity: .000001, average_cost: .0001,
    current_price: 10000, invested: 0, invested_exact: '0.00', current_value: .01, current_value_exact: '0.01',
    pnl: .01, pnl_exact: '0.01', pnl_pct: null, pnl_pct_exact: null, price_source: 'uploaded_current_price' }],
  summary: { total_invested: 0, total_invested_exact: '0.00', total_current_value: .01, total_current_value_exact: '0.01',
    total_pnl: .01, total_pnl_exact: '0.01', total_pnl_pct: null, total_pnl_pct_exact: null,
    winners: 1, losers: 0, flat: 0, priced_holdings: 1, missing_holdings: 0, coverage_pct: 100, valuation_complete: true,
    price_freshness_note: 'Stored reported prices.' },
}

test('since-purchase panel cannot turn an unavailable return into zero percent', () => {
  const markup = renderToStaticMarkup(React.createElement(SincePurchasePanel, { data: sincePurchase }))
  assert.doesNotMatch(markup, /0\.0%/)
  assert.match(markup, /₹0.01/)
})

test('since-purchase panel labels partial coverage and preserves authoritative amounts', () => {
  const data = { ...sincePurchase, summary: { ...sincePurchase.summary,
    total_current_value_exact: '999999999999999999999.99', total_pnl: null, total_pnl_exact: null,
    priced_holdings: 1, missing_holdings: 1, coverage_pct: 50, valuation_complete: false } }
  const markup = renderToStaticMarkup(React.createElement(SincePurchasePanel, { data }))
  assert.match(markup, /Available value \(partial\)/)
  assert.match(markup, /50% coverage/)
  assert.match(markup, /₹99,99,99,99,99,99,99,99,99,999.99/)
})
