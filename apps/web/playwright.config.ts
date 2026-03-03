import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  retries: 0,
  use: {
    baseURL: process.env.WEB_URL ?? "http://127.0.0.1:3000",
    headless: true,
  },
  reporter: [["line"]],
});
