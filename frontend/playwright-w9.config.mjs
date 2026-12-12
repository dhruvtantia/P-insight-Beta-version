import { defineConfig } from '@playwright/test';
import baseline from './playwright.config.mjs';
export default defineConfig({
  ...baseline,
  testDir:'./e2e-w9',
  timeout:180_000,
  outputDir:'../.local-reports/w9-playwright',
  projects:[{name:'account-lifecycle',use:{viewport:{width:1440,height:1000}}}],
});
