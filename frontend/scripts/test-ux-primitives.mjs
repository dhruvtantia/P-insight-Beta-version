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

const { placeMenu } = load('src/lib/menuPlacement.ts')
const { moveIndex } = load('src/lib/roving.ts')
const { holdProgress, HOLD_MS } = load('src/lib/holdToConfirm.ts')
const policy = load('src/lib/confirmPolicy.ts')

const vp = { width: 1000, height: 700 }
const rect = (left, top, w = 40, h = 36) => ({ left, top, right: left + w, bottom: top + h, width: w, height: h })

test('menu opens below the trigger and grows from its top edge', () => {
  const p = placeMenu({ trigger: rect(100, 100), menu: { width: 200, height: 120 }, viewport: vp, align: 'start' })
  assert.equal(p.side, 'bottom')
  assert.equal(p.top, 140)
  assert.equal(p.left, 100)
  assert.equal(p.originY, 0)
})

test('end alignment lines the menu right edge with the trigger and clamps inside the viewport', () => {
  const p = placeMenu({ trigger: rect(950, 10), menu: { width: 240, height: 100 }, viewport: vp, align: 'end' })
  assert.equal(p.left + 240 <= 1000 - 8, true)
  assert.equal(p.left >= 8, true)
  const q = placeMenu({ trigger: rect(2, 10), menu: { width: 240, height: 100 }, viewport: vp, align: 'end' })
  assert.equal(q.left, 8)
})

test('menu flips above when there is no room below and more room above', () => {
  const p = placeMenu({ trigger: rect(100, 640), menu: { width: 200, height: 200 }, viewport: vp, align: 'start' })
  assert.equal(p.side, 'top')
  assert.equal(p.top + 200 <= 640 - 4, true)
  assert.equal(p.originY, 200)
})

test('menu taller than both sides stays on the roomier side and gets a max height', () => {
  const p = placeMenu({ trigger: rect(100, 300), menu: { width: 200, height: 900 }, viewport: vp, align: 'start' })
  assert.ok(p.maxHeight <= 700 - 16)
  assert.ok(p.top >= 8)
})

test('origin x points at the trigger centre even after clamping', () => {
  const p = placeMenu({ trigger: rect(960, 10, 30), menu: { width: 300, height: 80 }, viewport: vp, align: 'start' })
  assert.equal(p.left, 1000 - 8 - 300)
  assert.equal(p.originX, 975 - p.left)
})

test('moveIndex wraps and supports home/end', () => {
  assert.equal(moveIndex(0, 'ArrowDown', 3), 1)
  assert.equal(moveIndex(2, 'ArrowDown', 3), 0)
  assert.equal(moveIndex(0, 'ArrowUp', 3), 2)
  assert.equal(moveIndex(1, 'Home', 3), 0)
  assert.equal(moveIndex(1, 'End', 3), 2)
  assert.equal(moveIndex(1, 'a', 3), null)
  assert.equal(moveIndex(0, 'ArrowDown', 0), null)
  assert.equal(moveIndex(0, 'ArrowRight', 3, 'horizontal'), 1)
  assert.equal(moveIndex(0, 'ArrowDown', 3, 'horizontal'), null)
})

test('holdProgress is clamped 0..1 and completes at the duration', () => {
  assert.equal(holdProgress(1000, 1000, HOLD_MS), 0)
  assert.equal(holdProgress(1000, 1000 + HOLD_MS / 2, HOLD_MS), 0.5)
  assert.equal(holdProgress(1000, 1000 + HOLD_MS * 3, HOLD_MS), 1)
  assert.equal(holdProgress(1000, 500, HOLD_MS), 0)
  assert.ok(HOLD_MS >= 1000 && HOLD_MS <= 2000)
})

class MemoryStorage {
  m = new Map()
  getItem(k) { return this.m.has(k) ? this.m.get(k) : null }
  setItem(k, v) { this.m.set(k, String(v)) }
  removeItem(k) { this.m.delete(k) }
  key(i) { return [...this.m.keys()][i] ?? null }
  get length() { return this.m.size }
}

test('tiers: irreversible actions are hold tier and never skippable', () => {
  assert.equal(policy.tierFor('portfolio.delete'), 'hold')
  assert.equal(policy.tierFor('account.delete'), 'hold')
  assert.equal(policy.tierFor('watchlist.remove'), 'confirm')
  assert.equal(policy.canSkipConfirm('portfolio.delete'), false)
  assert.equal(policy.canSkipConfirm('watchlist.remove'), true)
})

test('skip preference is per user, only skips confirm tier, and is reversible', () => {
  const s = new MemoryStorage()
  assert.equal(policy.shouldAsk('watchlist.remove', 'u1', s), true)
  policy.setSkipConfirm('u1', true, s)
  assert.equal(policy.shouldAsk('watchlist.remove', 'u1', s), false)
  assert.equal(policy.shouldAsk('watchlist.remove', 'u2', s), true)
  assert.equal(policy.shouldAsk('portfolio.delete', 'u1', s), true, 'hold tier always asks')
  assert.equal(policy.shouldAsk('account.delete', 'u1', s), true)
  policy.setSkipConfirm('u1', false, s)
  assert.equal(policy.shouldAsk('watchlist.remove', 'u1', s), true)
})

test('anonymous or broken storage never skips the prompt', () => {
  const s = new MemoryStorage()
  policy.setSkipConfirm(null, true, s)
  assert.equal(policy.shouldAsk('watchlist.remove', null, s), true)
  const broken = { getItem() { throw new Error('denied') }, setItem() { throw new Error('denied') }, removeItem() {}, key() { return null }, length: 0 }
  assert.equal(policy.shouldAsk('watchlist.remove', 'u1', broken), true)
  assert.doesNotThrow(() => policy.setSkipConfirm('u1', true, broken))
})

test('clearConfirmPrefs removes every user key and nothing else', () => {
  const s = new MemoryStorage()
  policy.setSkipConfirm('u1', true, s); policy.setSkipConfirm('u2', true, s)
  s.setItem('other', 'keep')
  policy.clearConfirmPrefs(s)
  assert.equal(s.getItem('other'), 'keep')
  assert.equal(policy.shouldAsk('watchlist.remove', 'u1', s), true)
  assert.equal(policy.shouldAsk('watchlist.remove', 'u2', s), true)
})

test('privateState clears confirm preferences on sign-out', () => {
  const src = fs.readFileSync(path.join(root, 'src/lib/privateState.ts'), 'utf8')
  assert.match(src, /clearPreferences\) clearConfirmPrefs\(\)/)
  const auth = fs.readFileSync(path.join(root, 'src/context/AuthContext.tsx'), 'utf8')
  assert.match(auth, /clearPrivateState\(true, true\)/, 'endSession (sign-out) clears preferences')
  assert.equal((auth.match(/clearPrivateState\(true, true\)/g) || []).length, 1, 'session restore must not wipe them')
})
