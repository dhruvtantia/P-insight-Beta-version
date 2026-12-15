/** Run only via tests.zerodha_browser, against an ephemeral local test instance. */
import assert from 'node:assert/strict'
import { chromium, expect } from '@playwright/test'

const port = Number(process.argv[2])
assert.ok(Number.isInteger(port) && port > 0 && port < 65536 && port !== 8765)
const site = 'http://127.0.0.1:' + port
const testBroker = 'http://localhost:' + port
const browser = await chromium.launch({channel: process.env.PINSIGHT_BROWSER_CHANNEL || 'chrome'})
try {
  const context = await browser.newContext({serviceWorkers:'block'})
  const page = await context.newPage()
  const unexpected = []
  let handoffs = 0
  await context.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin === site) return route.continue()
    if (url.origin === testBroker && url.pathname === '/test-login') {
      handoffs++
      assert.equal(url.searchParams.get('v'), '3')
      assert.equal(url.searchParams.get('api_key'), 'demo_app')
      const state = new URLSearchParams(url.searchParams.get('redirect_params')).get('state')
      assert.match(state, /^[\w-]{40,}$/)
      const params = new URLSearchParams({state, status:'success', action:'login', request_token:'sample_return'})
      return route.fulfill({contentType:'text/html', body:'<a href="' + site + '/kite/callback?' + params + '">Return</a>'})
    }
    unexpected.push(url.origin)
    return route.abort()
  })
  const button = name => page.getByRole('button', {name})
  await page.goto(site)
  await expect(page.getByText('Unlock private preview')).toBeVisible()
  const input = page.getByLabel('Local unlock code')
  await input.fill('incorrect')
  await button('Unlock').click()
  await expect(page.getByRole('alert')).toContainText('Check the local unlock code')
  await input.fill('sample-unlock')
  await button('Unlock').click()
  await expect(button('Continue to Kite')).toBeDisabled()
  await expect(page.getByLabel('Sample portfolio')).toHaveCount(0)
  await page.getByLabel('I agree').check()
  await button('Continue to Kite').click()
  await page.getByRole('link',{name:'Return'}).click()
  await expect(page).toHaveURL(site + '/')
  await expect(page.locator('.summary')).toContainText('₹615.00')
  await expect(page.getByText(/Zerodha · ••••01/)).toBeVisible()
  const text = await page.content()
  for (const secret of ['DE0001','sample-unlock','sample_return','fiction_only','temporary_sample']) {
    assert.equal(text.includes(secret), false)
  }
  await button('Clear and finish').click()
  await expect(page.getByText('Preview closed')).toBeVisible()
  assert.equal(handoffs, 1)
  assert.deepEqual(unexpected, [])
  console.log('PASS · isolated private UI with local test broker, masked owner and cleared preview')
} finally {
  await browser.close()
}
