import { test, expect } from '@playwright/test';

const browserProblems = new WeakMap();

// Same synthetic-user sign-in as core-journey.spec.mjs.
async function signIn(page, account = 1) {
  await page.goto('/login');
  await page.getByRole('button', { name: 'Sign in as synthetic user ' + account }).click();
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible();
}
async function fitsViewport(page) {
  const sizes = await page.evaluate(() => ({ width: innerWidth, document: document.documentElement.scrollWidth }));
  expect(sizes.document).toBeLessThanOrEqual(sizes.width + 1);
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
});
test.afterEach(async ({ page }) => {
  const problems = browserProblems.get(page);
  expect(problems?.unexpected ?? []).toEqual([]);
  expect(problems?.exceptions ?? []).toEqual([]);
});

test('signed-out landing page shows the headline, an unavailable market strip and the connect panel', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { level: 1, name: 'Understand what you actually own.' })).toBeVisible();

  const strip = page.getByRole('region', { name: 'Market snapshot' });
  await expect(strip.getByRole('listitem')).toHaveCount(8);
  await expect(strip.getByText('Unavailable', { exact: true })).toHaveCount(8);
  await expect(strip.getByRole('status')).toHaveText('Live market prices are not connected yet. Nothing here is a quote.');

  const panel = page.getByRole('region', { name: 'Get your portfolio in' });
  await expect(panel.getByText('Not signed in', { exact: true })).toBeVisible();
  await expect(panel.getByText('Sign in to link', { exact: true })).toBeVisible();
  await expect(panel.getByRole('link', { name: 'Upload a CSV or XLSX instead' })).toHaveAttribute('href', '/upload');
  await expect(panel.getByRole('link', { name: 'Sign in', exact: true })).toHaveAttribute('href', '/login');

  await expect(page).toHaveURL(/127\.0\.0\.1:\d+\/$/);
  await fitsViewport(page);
});

test('coming-soon broker and Google buttons are shown but cannot be used', async ({ page }) => {
  await page.goto('/');
  const panel = page.getByRole('region', { name: 'Get your portfolio in' });
  await expect(panel.getByText('Not signed in', { exact: true })).toBeVisible();
  for (const name of [/Link Zerodha/, /Continue with Google/]) {
    const button = panel.getByRole('button', { name });
    await expect(button).toBeVisible();
    await expect(button).toContainText('Coming soon');
    await expect(button).toBeDisabled();
  }
});

test('signed-in visitor stays on the landing page and can open the dashboard', async ({ page }) => {
  await signIn(page);
  await page.goto('/');
  const panel = page.getByRole('region', { name: 'Get your portfolio in' });
  await expect(panel.getByText('Signed in', { exact: true })).toBeVisible();
  await expect(panel.getByText('Not linked', { exact: true })).toBeVisible();
  await expect(panel.getByRole('link', { name: 'Open your dashboard' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Create account' })).toHaveCount(0);

  await page.getByRole('link', { name: 'Open dashboard', exact: true }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible();
});
