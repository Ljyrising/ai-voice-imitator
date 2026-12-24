import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from '@playwright/test'

const rootDir = path.dirname(fileURLToPath(import.meta.url))
const port = Number(process.env.E2E_PORT ?? 8011)
const pythonBinary =
  process.env.E2E_PYTHON ??
  path.resolve(rootDir, '..', 'backend', '.venv', 'Scripts', 'python.exe')
const dataDir = path.resolve(rootDir, 'test-results', 'e2e-data')
const baseEnv = Object.fromEntries(
  Object.entries(process.env).filter((entry): entry is [string, string] => typeof entry[1] === 'string'),
)

// The backend serves the built SPA from ../frontend/dist, so a single uvicorn
// process is enough for end-to-end tests (built via `npm run build`).
export default defineConfig({
  testDir: './e2e',
  timeout: 120_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: !!process.env.CI,
  reporter: [['list']],
  outputDir: 'test-results/artifacts',
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    launchOptions: {
      args: ['--no-proxy-server', '--autoplay-policy=no-user-gesture-required'],
    },
  },
  projects: [
    {
      name: 'msedge',
      use: { browserName: 'chromium', channel: 'msedge' },
    },
  ],
  webServer: {
    command: `"${pythonBinary}" -m uvicorn app.main:app --host 127.0.0.1 --port ${port}`,
    cwd: path.resolve(rootDir, '..', 'backend'),
    url: `http://127.0.0.1:${port}/api/health`,
    timeout: 120_000,
    reuseExistingServer: false,
    stdout: 'ignore',
    stderr: 'pipe',
    env: {
      ...baseEnv,
      TTS_PROVIDER: 'mock',
      TASK_BACKEND: 'inline',
      DATA_DIR: dataDir,
      ASR_ENABLED: 'false',
      LOG_LEVEL: 'WARNING',
      MOCK_DELAY_SECONDS: '0.2',
      CLEANUP_INTERVAL_MINUTES: '600',
      NO_PROXY: '127.0.0.1,localhost',
      no_proxy: '127.0.0.1,localhost',
      PYTHONUTF8: '1',
    },
  },
})
