// Bateria de testes de interface do Mensura.
// Usa o Google Chrome já instalado na máquina (channel: 'chrome'), sem baixar navegadores.
const { defineConfig, devices } = require('@playwright/test');

const CI = !!process.env.CI;
// No CI o Python vem do actions/setup-python (variável PYTHON); localmente, do .venv do projeto.
const PY = process.env.PYTHON || (process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python');

module.exports = defineConfig({
  testDir: './tests/e2e',
  timeout: 30_000,
  fullyParallel: true,
  forbidOnly: CI,
  // Uma nova tentativa no CI; teste que só passa na segunda aparece como "flaky" no relatório.
  retries: CI ? 1 : 0,
  reporter: CI ? [['list'], ['github'], ['html', { open: 'never' }]] : [['list']],
  use: {
    baseURL: 'http://127.0.0.1:8000',
    channel: 'chrome',
    headless: true,
    serviceWorkers: 'block',
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], channel: 'chrome' } },
    { name: 'mobile', use: { viewport: { width: 375, height: 760 }, isMobile: true, hasTouch: true, channel: 'chrome' } },
  ],
  webServer: {
    command: `${PY} -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`,
    url: 'http://127.0.0.1:8000/api/status',
    reuseExistingServer: !CI,
    timeout: 60_000,
  },
});
