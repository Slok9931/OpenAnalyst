import { existsSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

import { defineConfig, devices } from '@playwright/test';

// A separate copy of the app: its own ports, an empty database and a stand-in for the model.
const [WEB, API, MODEL] = [5190, 8190, 8191];
const backend = path.resolve(import.meta.dirname, '../backend');
const venv = path.join(backend, '.venv/bin/python');
const python = process.env.E2E_PYTHON ?? (existsSync(venv) ? venv : 'python');
// Kept in the environment, because every worker reads this file again.
const data = (process.env.E2E_DATA ??= mkdtempSync(path.join(tmpdir(), 'openanalyst-e2e-')));
process.env.E2E_MODEL_URL = `http://127.0.0.1:${MODEL}/v1`;

const server = { reuseExistingServer: false, timeout: 60_000 };

export default defineConfig({
  testDir: 'e2e',
  fullyParallel: true,
  workers: 3,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://localhost:${WEB}`,
    actionTimeout: 10_000,
    trace: 'retain-on-failure',
    // Any Chromium browser on this computer can be used in place of Playwright's own.
    launchOptions: { executablePath: process.env.E2E_BROWSER || undefined },
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      ...server,
      command: `"${python}" -c "from demo.model import make_server; make_server(${MODEL}, 0.1).serve_forever()"`,
      cwd: backend,
      url: `http://127.0.0.1:${MODEL}/v1/models`,
    },
    {
      ...server,
      command: `"${python}" -m alembic upgrade head && "${python}" -m uvicorn app.main:app --port ${API}`,
      cwd: backend,
      url: `http://localhost:${API}/api/v1/health`,
      env: {
        DATABASE_URL: `sqlite:///${path.join(data, 'test.db')}`,
        UPLOAD_STORAGE_DIR: path.join(data, 'uploads'),
        CORS_ORIGINS: `http://localhost:${WEB}`,
        RATE_LIMIT_REQUESTS: '10000',
        REGISTRATION_ENABLED: 'true',
        DEMO_MODE: 'true',
        RAZORPAY_KEY_ID: '',
        RAZORPAY_KEY_SECRET: '',
      },
    },
    {
      ...server,
      timeout: 240_000,
      command: `npm run build && npx next start -p ${WEB}`,
      url: `http://localhost:${WEB}/login`,
      env: { NEXT_PUBLIC_API_URL: `http://localhost:${API}` },
    },
  ],
});
