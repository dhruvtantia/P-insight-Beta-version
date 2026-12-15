/** Run through python -m tests.zerodha_browser with a disposable database. */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { chromium, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'

const port = Number(process.argv[2])
assert.ok(Number.isInteger(port) && port > 0 && port <= 65535 && port !== 8765)
const origin = 'http://127.0.0.1:' + port
test('local Zerodha demo in a clean browser', async t => {
  const browser = await chromium.launch({ channel: process.env.PINSIGHT_BROWSER_CHANNEL || 'chrome' })
  const context = await browser.newContext({ serviceWorkers:'block' })
  const page = await context.newPage()
  const unexpected = []
  await context.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) {
      unexpected.push(url.origin)
      return route.abort()
    }
    return route.continue()
  })
  page.on('pageerror', () => unexpected.push('script error'))
  const button = name => page.getByRole('button', { name })
  const start = async choice => {
    await expect(page.getByText('Offline sample')).toBeVisible()
    await page.getByLabel('Sample portfolio').selectOption(choice)
    const consent = page.getByLabel('Use fictional data')
    await expect(button('Start sample')).toBeDisabled()
    await consent.check()
    await button('Start sample').click()
    await expect(button('Return with sample')).toBeVisible()
  }
  const approve = async choice => {
    await start(choice)
    await button('Return with sample').click()
    await expect(page).toHaveURL(origin + '/')
  }
  const clear = async () => {
    await button('Clear preview').click()
    await expect(button('Start sample')).toBeDisabled()
  }
  const layout = async () => {
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
    const result = await new AxeBuilder({ page }).analyze()
    assert.deepEqual(result.violations.map(item => [item.id, item.nodes.map(node => node.target)]), [])
  }
  try {
    await page.goto(origin)
    await expect(page.getByText('Offline sample')).toBeVisible()
    await t.test('landing, consent and cancellation', async () => {
      await layout()
      await start('balanced')
      await button('Cancel').click()
      await expect(page.getByRole('alert')).toContainText('cancelled')
      await clear()
    })
    await t.test('cross-site navigation back, replay and clearing in another tab', async () => {
      await start('balanced')
      const state = new URL(page.url()).searchParams.get('state')
      const result = await context.request.post(origin + '/kite/sample', {
        data: {state, allow:true}, headers:{Origin:origin, 'X-Preview':'1'},
      })
      const callback = new URL((await result.json()).target, origin)
      assert.equal(callback.origin, origin)
      assert.equal(callback.pathname, '/kite/callback')
      // A second site fulfilled entirely by Playwright. The top-level return must carry the Lax cookie.
      const fixture = 'http://localhost:8765/simulated-login'
      await page.route(fixture, route => route.fulfill({
        contentType:'text/html', body:'<a href="' + callback.href + '">Continue</a>',
      }))
      await page.goto(fixture)
      await page.getByRole('link', {name:'Continue'}).click()
      await expect(page).toHaveURL(origin + '/')
      await expect(page.locator('.summary')).toContainText('₹615.00')
      const other = await context.newPage()
      await other.goto(callback.href)
      await expect(other).toHaveURL(origin + '/invalid')
      await expect(other.getByRole('alert')).toContainText('already used')
      await other.getByRole('button', {name:'Clear preview'}).click()
      await expect(other.getByText('Try a Zerodha import')).toBeVisible()
      await other.close()
      await expect(page.getByRole('alert')).toContainText('closed', {timeout:8000})
      await expect(page.getByRole('article')).toHaveCount(0)
      await page.reload()
    })
    await t.test('priced holdings, row count, matching, quantity explanation and clean URL', async () => {
      await approve('balanced')
      await expect(page.locator('.summary')).toContainText('₹600.00')
      await expect(page.locator('.summary')).toContainText('₹615.00')
      await expect(page.locator('.summary')).toContainText('₹15.00')
      await expect(page.getByRole('article')).toHaveCount(2)
      await expect(page.getByRole('article').nth(1)).toContainText('60.98%')
      await page.getByText('Units and P&L breakdown').last().click()
      await expect(page.getByText(/Settled 4 \+ pending 1/)).toBeVisible()
      await page.getByLabel('Rows in sample').fill('3')
      await expect(page.getByText('Row count differs')).toBeVisible()
      await page.getByLabel('Rows in sample').fill('2')
      for (const box of await page.getByLabel('Match').all()) await box.check()
      await expect(page.getByText('All rows checked')).toBeVisible()
      await layout()
      if (process.env.PINSIGHT_SAMPLE_SCREEN) await page.screenshot({ path:process.env.PINSIGHT_SAMPLE_SCREEN, fullPage:true })
      await page.reload()
      await expect(page.getByText('0 of 2 matched')).toBeVisible()
      assert.deepEqual(await page.evaluate(() => [localStorage.length, sessionStorage.length, document.cookie]), [0,0,''])
      const second = await browser.newPage()
      await second.goto(origin)
      await expect(second.getByText('Try a Zerodha import')).toBeVisible()
      await expect(second.getByText('SAMPLE-A')).toHaveCount(0)
      await second.close()
      await clear()
    })
    await t.test('mobile review, omissions, missing price, exclusions and filter', async () => {
      await page.setViewportSize({width:375, height:812})
      await layout()
      await approve('review')
      await expect(page.getByRole('article')).toHaveCount(4)
      await expect(page.getByRole('status')).toContainText('3 of 4 need review')
      await expect(page.locator('.summary')).toContainText('₹240.00')
      await expect(page.locator('.summary')).toContainText('Withheld')
      await page.getByLabel('Only issues').check()
      await expect(page.getByRole('article')).toHaveCount(3)
      await expect(page.getByText('Last price unavailable.')).toBeVisible()
      await layout()
      await clear()
    })
    await t.test('empty account', async () => {
      await approve('empty')
      await expect(page.getByText('No delivery holdings returned')).toBeVisible()
      await expect(page.getByRole('article')).toHaveCount(0)
      await button('Try another sample').click()
      await expect(button('Start sample')).toBeDisabled()
    })
    for (const [choice, message] of [['different','Different Kite account'],['unavailable','temporarily unavailable']]) {
      await t.test(choice, async () => {
        await approve(choice)
        await expect(page.getByRole('alert')).toContainText(message)
        await expect(page.getByRole('article')).toHaveCount(0)
        await clear()
      })
    }
    await t.test('save, refresh, compare changes and reopen after failed sync', async () => {
      const confirm = async name => {
        await expect(button(name)).toBeDisabled()
        await page.getByLabel('Rows in sample').fill('2')
        for (const box of await page.getByLabel('Match').all()) await box.check()
        await button(name).click()
      }
      await approve('balanced')
      await confirm('Save portfolio')
      await expect(page.getByRole('heading',{name:'Portfolio saved'})).toBeVisible()
      await clear()
      await approve('balanced')
      await confirm('Confirm unchanged')
      await expect(page.getByText('Already up to date')).toBeVisible()
      await clear()
      await approve('changed')
      await expect(page.getByText('Changes from version 1')).toBeVisible()
      await expect(page.getByText(/Remove SAMPLE-B/)).toBeVisible()
      await layout()
      await confirm('Confirm sync')
      await expect(page.getByText('Changes saved')).toBeVisible()
      await expect(page.locator('.summary')).toContainText('₹545.00')
      await clear()
      await approve('unavailable')
      await expect(page.getByRole('alert')).toContainText('temporarily unavailable')
      await button('Open saved holdings').click()
      await expect(page.getByText(/Version 2 · Last successful/)).toBeVisible()
      await expect(page.locator('.summary')).toContainText('₹545.00')
      await expect(page.getByText('SAMPLE-C',{exact:false})).toBeVisible()
      await expect(page.getByText('SAMPLE-B',{exact:false})).toHaveCount(0)
      await layout()
      await clear()
    })
    assert.deepEqual(unexpected, [])
  } finally {
    if (await button('Clear preview').isVisible()) await button('Clear preview').click()
    await browser.close()
  }
})
