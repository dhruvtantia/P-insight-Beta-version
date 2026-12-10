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
    name => name.startsWith('@/') ? load('src/' + name.slice(2)) : local(name), testModule, testModule.exports,
  )
  return testModule.exports
}

const { PortfolioPreviewTable } = load('src/components/upload/PortfolioPreviewTable.tsx')
const { ColumnMapper } = load('src/components/upload/ColumnMapper.tsx')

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
})
