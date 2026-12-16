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
function load(relative) {
  const filename = path.join(root, relative + '.ts')
  const mod = { exports: {} }
  const output = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText
  vm.runInThisContext('(function(require,module,exports){' + output + '\n})', { filename })(require, mod, mod.exports)
  return mod.exports
}
const { usesPersonalFeed, PERSONAL_FEED_NOTICE } = load('src/lib/personalFeed')

test('shown when any holding price comes from yfinance', () => {
  assert.equal(usesPersonalFeed([{ price_observation: { source: 'uploaded_csv' } }, { price_observation: { source: 'yfinance' } }]), true)
})
test('shown when the price source is the personal feed', () => {
  assert.equal(usesPersonalFeed([{ price_observation: { source: 'personal_feed' } }]), true)
})
test('hidden for uploaded prices, missing observations and empty lists', () => {
  assert.equal(usesPersonalFeed([{ price_observation: { source: 'uploaded_csv' } }, { price_observation: null }, {}]), false)
  assert.equal(usesPersonalFeed([]), false)
})
test('notice says personal use and no redistribution', () => {
  assert.match(PERSONAL_FEED_NOTICE, /personal use/i)
  assert.match(PERSONAL_FEED_NOTICE, /redistribut/i)
})
