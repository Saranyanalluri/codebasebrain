import { defineConfig } from "@playwright/test";

const externalUrl = process.env.CODEBASEBRAIN_E2E_URL;
const apiPort = Number(process.env.CODEBASEBRAIN_E2E_API_PORT || 8100);
const uiPort = Number(process.env.CODEBASEBRAIN_E2E_UI_PORT || 5180);
const apiUrl = `http://127.0.0.1:${apiPort}`;
const uiUrl = `http://127.0.0.1:${uiPort}`;
const python = process.env.CODEBASEBRAIN_E2E_PYTHON || "python";

export default defineConfig({
  testDir: "./tests",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL: externalUrl || uiUrl,
    launchOptions: { executablePath: process.env.CODEBASEBRAIN_E2E_BROWSER },
  },
  webServer: externalUrl ? undefined : [
    {
      command: `"${python}" -m tests.browser_api --port ${apiPort}`,
      cwd: "..",
      url: `${apiUrl}/ready`,
    },
    {
      command: `npm run dev -- --port ${uiPort} --strictPort`,
      env: { CODEBASEBRAIN_VITE_API_URL: apiUrl },
      url: uiUrl,
    },
  ],
});
