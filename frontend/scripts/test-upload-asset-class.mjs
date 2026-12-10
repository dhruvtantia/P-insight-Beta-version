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
    name => name === '@/lib/supabaseClient' ? { getAccessToken: async () => null }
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
