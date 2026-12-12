import { defineConfig } from '@playwright/test';

if (!process.env.PINSIGHT_W8_FRONTEND_URL || !process.env.PINSIGHT_W8_API_URL) {
  throw new Error('Run browser tests through scripts/check_w8_browser.py with its disposable synthetic services.');
}

export default defineConfig({
  testDir: './e2e',
  timeout: 90_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  reporter: [['list']],
  outputDir: '../.local-reports/w8-playwright',
  use: {
    baseURL: process.env.PINSIGHT_W8_FRONTEND_URL,
    browserName: 'chromium',
    channel: process.env.PINSIGHT_BROWSER_CHANNEL || undefined,
    headless: true,
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
    trace: 'off',
    video: 'off',
    screenshot: 'off',
  },
  projects: [
    { name: 'desktop', use: { viewport: { width: 1440, height: 1000 } } },
    { name: 'mobile', use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } },
  ],
});
