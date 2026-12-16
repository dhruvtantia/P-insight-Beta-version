import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { readFile, mkdir } from 'node:fs/promises';
import path from 'node:path';

const api = process.env.PINSIGHT_W8_API_URL;
const backend = process.env.PINSIGHT_W8_BACKEND;
const csv = Buffer.from('ticker,name,quantity,average_cost,current_price,asset_class,currency,sector\nW8ALPHA,Synthetic Alpha,2,10,12,Equity,INR,Technology\nW8MISSING,Synthetic Missing,3,20,,ETF,INR,Unknown\n');
const refreshed = Buffer.from('ticker,name,quantity,average_cost,current_price,asset_class,currency,sector\nW8REFRESH,Synthetic Refresh,4,20,25,Equity,INR,Technology\n');
let worker;
const browserProblems = new WeakMap();

async function stopWorker() {
  if (!worker) return;
  const owned = worker; worker = null;
  if (owned.exitCode === null) {
    const finished = once(owned, 'exit');
    owned.kill('SIGTERM');
    await Promise.race([finished, new Promise((_, reject) => setTimeout(() => { owned.kill('SIGKILL'); reject(new Error('Worker did not stop')); }, 10_000).unref())]);
  }
}
function startWorker() {
  if (worker) throw new Error('Worker already started');
  worker = spawn(process.env.PINSIGHT_W8_PYTHON, ['-m', 'app.jobs_worker'], { cwd: backend, env: process.env, stdio: 'ignore' });
}
async function session(page) { return page.evaluate(() => JSON.parse(sessionStorage.getItem('p-insight-local-session'))); }
async function headers(page) { return { Authorization: 'Bearer ' + (await session(page)).access_token }; }
async function signIn(page, account = 1) {
  await page.goto('/login');
  await page.getByRole('button', { name: 'Sign in as synthetic user ' + account }).click();
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible();
}
async function logout(page) {
  await page.getByRole('button', { name: 'Open account menu' }).click();
  await page.getByRole('menuitem', { name: 'Log out', exact: true }).click();
  await expect(page).toHaveURL(/\/login$/);
}
async function clean(page) {
  for (const account of ['first', 'second']) {
    const issued = await page.request.post(api + '/local/session', { data: { account } });
    expect(issued.status()).toBe(200);
    const h = { Authorization: 'Bearer ' + (await issued.json()).access_token };
    const response = await page.request.get(api + '/api/v1/portfolios/', { headers: h });
    expect(response.status()).toBe(200);
    for (const item of (await response.json()).portfolios) {
      expect((await page.request.delete(api + '/api/v1/portfolios/' + item.id, { headers: h })).status()).toBe(200);
    }
  }
}
async function reviewFile(page, content = csv, name = 'synthetic.csv', recovering = false) {
  await page.getByLabel('Portfolio file', { exact: true }).setInputFiles({ name, mimeType: name.endsWith('.xlsx')
    ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' : 'text/csv', buffer: content });
  await expect(page.getByLabel('Ticker / Symbol column')).toBeVisible();
  if (recovering) await expect(page.getByLabel('Quantity column', { exact: true })).toBeDisabled();
  await page.getByRole('button', { name: 'Preview data', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Review data', exact: true })).toBeVisible();
}
async function selectPortfolio(page, id) {
  await page.locator('button[aria-label^="Active portfolio"]').click();
  await page.locator('[role="menuitemradio"][data-portfolio-id="' + id + '"]').click();
}

async function importFile(page, content = csv, name = 'synthetic.csv') {
  await page.goto('/upload?new=1');
  await reviewFile(page, content, name);
  await page.getByRole('button', { name: /^Import \d+ holdings?$/ }).click();
  await expect(page.getByRole('heading', { name: 'Import saved', exact: true })).toBeVisible();
  await expect(page).toHaveURL(/portfolio_id=\d+&revision_id=\d+/);
  const params = new URL(page.url()).searchParams;
  return { portfolioId: Number(params.get('portfolio_id')), revisionId: Number(params.get('revision_id')), jobId: Number(params.get('job_id')) };
}
async function owned(page) { return (await (await page.request.get(api + '/api/v1/portfolios/', { headers: await headers(page) })).json()).portfolios; }
async function waitTerminal(page, id) {
  await expect.poll(async () => {
    // The observer is an idempotent read. Retry one transport reset only;
    // HTTP errors, wrong ownership and non-terminal results still fail normally.
    const response = await page.request.get(api + '/api/v1/upload/jobs/' + id,
      { headers: await headers(page), timeout: 5000, maxRetries: 1 });
    expect(response.status()).toBe(200);
    return (await response.json()).state;
  }, { timeout: 40_000 }).toMatch(/^(succeeded|partial|failed|cancelled|superseded)$/);
}
async function layout(page) {
  const sizes = await page.evaluate(() => ({ width: innerWidth, document: document.documentElement.scrollWidth,
    main: document.querySelector('main')?.getBoundingClientRect().width }));
  expect(sizes.document).toBeLessThanOrEqual(sizes.width + 1);
  expect(sizes.main).toBeGreaterThanOrEqual(Math.min(300, sizes.width));
}
async function accessibility(page) {
  const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
  expect(result.violations.map(item => ({ id: item.id, nodes: item.nodes.map(node => node.target) }))).toEqual([]);
}

test.beforeEach(async ({ page }) => {
  const unexpected = [];
  const exceptions = [];
  browserProblems.set(page, { unexpected, exceptions });
  page.on('pageerror', error => exceptions.push(error.message));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.hostname === '127.0.0.1' || ['about:', 'data:', 'blob:'].includes(url.protocol)) return route.continue();
    unexpected.push(url.hostname);
    return route.abort();
  });
  await clean(page);
  await signIn(page);
});
test.afterEach(async ({ page }) => {
  await stopWorker();
  const problems = browserProblems.get(page);
  expect(problems?.unexpected ?? []).toEqual([]);
  expect(problems?.exceptions ?? []).toEqual([]);
});

test('CSV/XLSX journey persists queued work, switches, refreshes and logs out', async ({ page }) => {
  const first = await importFile(page);
  await expect(page.getByText('Enrichment is queued.', { exact: false })).toBeVisible();
  await page.reload();
  await expect(page.getByText('Enrichment is queued.', { exact: false })).toBeVisible();
  expect(Number(new URL(page.url()).searchParams.get('job_id'))).toBe(first.jobId);
  startWorker(); await waitTerminal(page, first.jobId);
  await page.getByRole('button', { name: 'Go to Dashboard', exact: true }).click();
  await expect(page.getByText('Available Value (partial)', { exact: true })).toBeVisible();
  await expect(page.getByText('1/2 holdings priced · 50% coverage', { exact: true })).toBeVisible();
  await page.goto('/holdings');
  await expect(page.getByRole('cell', { name: 'W8ALPHA', exact: true })).toBeVisible();
  await expect(page.getByText('Partial price coverage:', { exact: false })).toBeVisible();
  const h = await headers(page);
  expect((await page.request.patch(api + '/api/v1/portfolios/' + first.portfolioId + '/rename', { headers: h, data: { name: 'CSV portfolio' } })).status()).toBe(200);
  const xlsx = await readFile(path.join(backend, 'tests/fixtures/w4/golden.xlsx'));
  const second = await importFile(page, xlsx, 'synthetic-golden.xlsx');
  expect(second.portfolioId).not.toBe(first.portfolioId);
  await waitTerminal(page, second.jobId);
  await page.getByRole('button', { name: 'View holdings', exact: true }).click();
  await expect(page.getByRole('cell', { name: 'W8ALPHA', exact: true })).toHaveCount(0);
  await selectPortfolio(page, String(first.portfolioId));
  await expect(page.getByRole('cell', { name: 'W8ALPHA', exact: true })).toBeVisible();
  await page.goto('/portfolios');
  const card = page.getByRole('article', { name: 'CSV portfolio', exact: true });
  await card.getByRole('button', { name: 'Rename', exact: true }).click();
  await card.getByLabel('Portfolio name', { exact: true }).fill('Browser renamed CSV');
  await card.getByRole('button', { name: 'Save name', exact: true }).click();
  const renamed = page.getByRole('article', { name: 'Browser renamed CSV', exact: true });
  await expect(renamed).toBeVisible();
  await renamed.getByRole('button', { name: 'Refresh from file', exact: true }).click();
  await reviewFile(page, refreshed, 'synthetic-refresh.csv');
  await page.getByRole('button', { name: 'Refresh 1 holding', exact: true }).click();
  await expect(page).toHaveURL(/\/upload\?portfolio_id=/);
  const refresh = new URL(page.url()).searchParams;
  expect(Number(refresh.get('revision_id'))).not.toBe(first.revisionId);
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Import saved', exact: true })).toBeVisible();
  await waitTerminal(page, Number(refresh.get('job_id')));
  await page.getByRole('button', { name: 'View holdings', exact: true }).click();
  await expect(page.getByRole('cell', { name: 'W8REFRESH', exact: true })).toBeVisible();
  const token = (await session(page)).access_token;
  await logout(page);
  expect((await page.request.get(api + '/api/v1/portfolios/', { headers: { Authorization: 'Bearer ' + token } })).status()).toBe(401);
  await page.goto('/holdings'); await expect(page).toHaveURL(/\/login$/);
});

test('lost acceptance reply reloads and recovers the same durable command', async ({ page }) => {
  await importFile(page);
  const earlierProgress = page.url();
  let lost = false, accepted;
  await page.route('**/api/v1/upload/v2/confirm', async route => {
    if (lost) return route.continue();
    lost = true;
    const response = await route.fetch(); expect(response.status()).toBe(200); accepted = await response.json();
    await route.abort('connectionreset');
  });
  await page.goto('/upload?new=1');
  await reviewFile(page);
  await page.getByRole('button', { name: 'Import 2 holdings', exact: true }).click();
  await expect(page.getByText('The import result could not be confirmed', { exact: true })).toBeVisible();
  await expect(page.locator('button[aria-label^=\"Active portfolio\"]')).toHaveAttribute('data-portfolio-id', String(accepted.portfolio_id));
  await page.goto(earlierProgress);
  await expect(page.getByRole('heading', { name: 'Import saved', exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'Recover that import', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Upload Portfolio', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText('An earlier import response was not confirmed.', { exact: false })).toBeVisible();
  await reviewFile(page, csv, 'synthetic.csv', true);
  await page.getByRole('button', { name: 'Import 2 holdings', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Import saved', exact: true })).toBeVisible();
  await expect(page).toHaveURL(new RegExp('portfolio_id=' + accepted.portfolio_id + '&revision_id=' + accepted.revision_id + '&job_id=' + accepted.job_id));
  expect(Number(new URL(page.url()).searchParams.get('portfolio_id'))).toBe(accepted.portfolio_id);
  expect(Number(new URL(page.url()).searchParams.get('revision_id'))).toBe(accepted.revision_id);
  expect(Number(new URL(page.url()).searchParams.get('job_id'))).toBe(accepted.job_id);
  expect((await owned(page)).length).toBe(2);
});

test('cancel/retry survives reload and terminal jobs stop automatic polling', async ({ page }) => {
  const saved = await importFile(page);
  await page.getByRole('button', { name: 'Cancel enrichment', exact: true }).click();
  await expect(page.getByText('Enrichment was cancelled.', { exact: false })).toBeVisible();
  let acceptedRetry, retryCommand;
  await page.route('**/api/v1/upload/jobs/' + saved.jobId + '/retry', async route => {
    const command = route.request().postDataJSON().command_id;
    if (acceptedRetry) { expect(command).toBe(retryCommand); return route.continue(); }
    retryCommand = command;
    const response = await route.fetch(); expect(response.status()).toBe(200);
    acceptedRetry = await response.json();
    await route.abort('connectionreset');
  });
  await page.getByRole('button', { name: 'Retry enrichment', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Recover retry result', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: 'Retry enrichment', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Recover retry result', exact: true }).click();
  await expect(page.getByText('Enrichment is queued.', { exact: false })).toBeVisible();
  await expect(page).toHaveURL(new RegExp('job_id=' + acceptedRetry.job_id + '$'));
  const next = Number(new URL(page.url()).searchParams.get('job_id'));
  expect(next).not.toBe(saved.jobId);
  expect(next).toBe(acceptedRetry.job_id);
  await page.reload(); await expect(page.getByText('Enrichment is queued.', { exact: false })).toBeVisible();
  startWorker(); await waitTerminal(page, next);
  await expect(page.getByText('Progress is saved. Automatic polling has stopped.', { exact: true })).toBeVisible({ timeout: 15_000 });
  let polls = 0;
  page.on('request', request => { if (new URL(request.url()).pathname === '/api/v1/upload/jobs/' + next) polls++; });
  await page.waitForTimeout(2500);
  expect(polls).toBe(0);
});

test('late old-session data and foreign direct progress never appear after logout', async ({ page }) => {
  const saved = await importFile(page);
  await page.evaluate(({ owner, jobId }) => sessionStorage.setItem('p-insight-job-retry:' + owner + ':pending',
    JSON.stringify({ jobId, key: crypto.randomUUID() })), { owner: (await session(page)).user.id, jobId: saved.jobId });
  await page.getByRole('button', { name: 'Go to Dashboard', exact: true }).click();
  await expect(page.getByText('W8ALPHA', { exact: true }).first()).toBeVisible();
  let release, holding = false;
  const held = new Promise(resolve => { release = resolve; });
  await page.route('**/api/v1/portfolio/full?**', async route => {
    if (holding) return route.continue();
    holding = true; const response = await route.fetch(); await held;
    await route.fulfill({ response }).catch(() => {});
  });
  await page.getByRole('button', { name: 'Reload portfolio', exact: true }).click();
  await expect.poll(() => holding).toBe(true);
  await logout(page); await signIn(page, 2);
  expect(await page.evaluate(() => Object.keys(sessionStorage).filter(key => key.startsWith('p-insight-job-retry:')))).toEqual([]);
  release();
  await expect(page.getByText('No portfolio uploaded yet', { exact: true })).toBeVisible();
  await expect(page.getByText('W8ALPHA', { exact: true })).toHaveCount(0);
  const h = await headers(page);
  expect((await page.request.get(api + '/api/v1/portfolios/' + saved.portfolioId, { headers: h })).status()).toBe(404);
  expect((await page.request.get(api + '/api/v1/upload/jobs/' + saved.jobId, { headers: h })).status()).toBe(404);
  await page.goto('/upload?portfolio_id=' + saved.portfolioId + '&revision_id=' + saved.revisionId + '&job_id=' + saved.jobId);
  await expect(page.getByRole('alert').filter({ hasText: 'Resource not found' })).toBeVisible();
  await expect(page.getByText('W8ALPHA', { exact: true })).toHaveCount(0);
});

test('service failures retry honestly and deferred direct routes issue no feature calls', async ({ page }) => {
  await importFile(page);
  await page.getByRole('button', { name: 'Go to Dashboard', exact: true }).click();
  await expect(page.getByText('Available Value (partial)', { exact: true })).toBeVisible();
  let fail = true;
  await page.route('**/api/v1/portfolio/full?**', route => {
    if (!fail) return route.continue(); fail = false;
    return route.fulfill({ status: 503, json: { detail: 'Synthetic service outage' } });
  });
  await page.getByRole('button', { name: 'Reload portfolio', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Showing stale portfolio data', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Retry', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Showing stale portfolio data', exact: true })).toHaveCount(0);
  let unavailable = true;
  await page.route('**/api/v1/system/features', route => {
    if (!unavailable) return route.continue();
    return route.fulfill({ status: 503, json: { detail: 'Synthetic feature outage' } });
  });
  await page.reload();
  await expect(page.getByRole('button', { name: 'Retry availability', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Retry availability', exact: true }).focus();
  unavailable = false;
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible();
  const forbidden = [];
  page.on('request', request => { if (/\/api\/v1\/(news|peers|quant|advisor)/.test(new URL(request.url()).pathname)) forbidden.push(request.url()); });
  for (const route of ['/news', '/peers', '/screener']) {
    await page.goto(route);
    await expect(page.getByRole('heading', { name: 'Feature unavailable', exact: true })).toBeVisible();
  }
  expect(forbidden).toEqual([]);
});

test('saved session verification can retry an outage and expired credentials are cleared', async ({ page }) => {
  const original = await session(page);
  let unavailable = true;
  await page.route('**/api/v1/account/session', route => {
    if (!unavailable) return route.continue(); unavailable = false;
    return route.fulfill({ status: 503, json: { detail: 'Synthetic verification outage' } });
  });
  await page.reload();
  await page.getByRole('button', { name: 'Retry saved session', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible();
  expect((await session(page)).access_token).toBe(original.access_token);
  await page.evaluate(() => {
    const value = JSON.parse(sessionStorage.getItem('p-insight-local-session'));
    value.expires_at = 1;
    sessionStorage.setItem('p-insight-local-session', JSON.stringify(value));
  });
  await page.reload(); await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toHaveCount(0);
});

test('upload, mapping, preview and holdings fit the viewport and pass accessibility checks', async ({ page }, info) => {
  await page.goto('/upload');
  await expect(page.getByRole('heading', { name: 'Upload Portfolio', exact: true })).toBeVisible();
  await layout(page); await accessibility(page);
  await page.getByLabel('Portfolio file', { exact: true }).setInputFiles({ name: 'synthetic.csv', mimeType: 'text/csv', buffer: csv });
  await expect(page.getByLabel('Ticker / Symbol column')).toBeVisible();
  await layout(page); await accessibility(page);
  await page.getByRole('button', { name: 'Preview data', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Review data', exact: true })).toBeVisible();
  await layout(page); await accessibility(page);
  await mkdir(process.env.PINSIGHT_W8_SCREENSHOTS, { recursive: true });
  await page.screenshot({ path: path.join(process.env.PINSIGHT_W8_SCREENSHOTS, info.project.name + '-upload.png'), fullPage: true });
  await page.getByRole('button', { name: 'Import 2 holdings', exact: true }).click();
  await page.getByRole('button', { name: 'View holdings', exact: true }).click();
  await expect(page.getByRole('cell', { name: 'W8ALPHA', exact: true })).toBeVisible();
  await layout(page); await accessibility(page);
  await page.screenshot({ path: path.join(process.env.PINSIGHT_W8_SCREENSHOTS, info.project.name + '-holdings.png'), fullPage: true });
  if (info.project.name === 'mobile') {
    await page.getByRole('button', { name: 'Open navigation', exact: true }).click();
    await expect(page.getByRole('dialog', { name: 'Navigation', exact: true })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog', { name: 'Navigation', exact: true })).not.toBeVisible();
    await expect(page.getByRole('button', { name: 'Open navigation', exact: true })).toBeFocused();
  }
});

test('invalid files and mappings do not save rows and can recover to a valid import', async ({ page }) => {
  await page.goto('/upload');
  let parses = 0;
  page.on('request', request => { if (new URL(request.url()).pathname === '/api/v1/upload/parse') parses++; });
  await page.getByLabel('Portfolio file', { exact: true }).setInputFiles({ name: 'synthetic.exe', mimeType: 'application/octet-stream', buffer: Buffer.from('synthetic') });
  await expect(page.getByText('is not a supported format', { exact: false })).toBeVisible();
  expect(parses).toBe(0);
  await page.getByLabel('Portfolio file', { exact: true }).setInputFiles({ name: 'synthetic-invalid.csv', mimeType: 'text/csv', buffer: Buffer.from('a,b,c\nW8INVALID,not-a-number,10\n') });
  await expect(page.getByLabel('Ticker / Symbol column')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Preview data', exact: true })).toBeDisabled();
  await page.getByLabel('Ticker / Symbol column').selectOption('a');
  await page.getByLabel('Quantity column', { exact: true }).selectOption('b');
  await page.getByLabel('Average Cost column', { exact: true }).selectOption('c');
  await page.getByRole('button', { name: 'Preview data', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Rejected rows', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Import 0 holdings', exact: true })).toBeDisabled();
  expect((await owned(page)).length).toBe(0);
  await page.getByRole('button', { name: 'Edit columns', exact: true }).click();
  await page.getByRole('button', { name: 'Choose another file', exact: true }).click();
  await reviewFile(page);
  await page.getByRole('button', { name: 'Import 2 holdings', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Import saved', exact: true })).toBeVisible();
});

test('late prior-selection replies cannot replace a newer choice and CRUD reconciles active selection', async ({ page }) => {
  const first = await importFile(page);
  const second = await importFile(page, Buffer.from(csv.toString().replace('W8ALPHA', 'W8BETA')), 'synthetic-second.csv');
  await page.getByRole('button', { name: 'Go to Dashboard', exact: true }).click();
  await expect(page.getByText('W8BETA', { exact: true }).first()).toBeVisible();
  let release, holding = false;
  const held = new Promise(resolve => { release = resolve; });
  await page.route('**/api/v1/portfolio/full?**', async route => {
    if (holding || Number(new URL(route.request().url()).searchParams.get('portfolio_id')) !== first.portfolioId) return route.continue();
    holding = true; const response = await route.fetch(); await held;
    await route.fulfill({ response }).catch(() => {});
  });
  await selectPortfolio(page, String(first.portfolioId));
  await expect.poll(() => holding).toBe(true);
  await selectPortfolio(page, String(second.portfolioId));
  await expect(page.getByText('W8BETA', { exact: true }).first()).toBeVisible();
  release(); await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await expect(page.getByText('W8ALPHA', { exact: true })).toHaveCount(0);
  await page.goto('/portfolios');
  await page.getByLabel('New portfolio name', { exact: true }).fill('Synthetic empty portfolio');
  await page.getByRole('button', { name: 'Create empty portfolio', exact: true }).click();
  const card = page.getByRole('article', { name: 'Synthetic empty portfolio', exact: true });
  await expect(card).toBeVisible();
  await card.getByRole('button', { name: 'Make active', exact: true }).click();
  await expect(card.getByText('Active portfolio', { exact: true })).toBeVisible();
  await card.getByRole('button', { name: 'Delete', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Delete portfolio?', exact: true });
  await dialog.getByLabel(/Type .* to confirm instead/).fill(await card.getByRole('heading', { level: 2 }).innerText());
  await dialog.getByRole('button', { name: 'Delete portfolio (typed)', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(card).toHaveCount(0);
  const h = await headers(page);
  const listing = await (await page.request.get(api + '/api/v1/portfolios/', { headers: h })).json();
  expect(listing.portfolios.filter(item => item.is_active).length).toBe(1);
  await expect(page.locator('button[aria-label^=\"Active portfolio\"]')).toHaveAttribute('data-portfolio-id', String(listing.active_id));
});
