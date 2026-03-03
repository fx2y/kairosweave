import { type APIRequestContext, expect, test } from "@playwright/test";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

async function createTrace(seedRequest: APIRequestContext) {
  const created = await seedRequest.post(`${API_BASE}/api/v1/traces`, {
    data: {
      policy_id: "policy.e2e",
      policy_ver: 1,
      context_bundle_hash: "ctx-e2e",
    },
  });
  expect(created.ok()).toBeTruthy();
  const trace = await created.json();
  const traceId = String(trace.id);

  const events = [
    {
      kind: "tool.call.started",
      payload: { tool: "search", q: "e2e" },
      idempotency_key: `e2e-${traceId}-1`,
    },
    {
      kind: "tool.call.completed",
      payload: { tool: "search", ok: true },
      idempotency_key: `e2e-${traceId}-2`,
    },
    {
      kind: "write.committed",
      payload: { resource_kind: "fact", resource_id: "e2e-fact" },
      idempotency_key: `e2e-${traceId}-3`,
    },
  ];
  for (const event of events) {
    const appended = await seedRequest.post(`${API_BASE}/api/v1/traces/${traceId}/events`, {
      data: event,
    });
    expect(appended.ok()).toBeTruthy();
  }
  return traceId;
}

test("trace console flow replay -> audit -> time -> graph", async ({ page, request }) => {
  const traceId = await createTrace(request);
  await page.goto(`/traces/${traceId}`);

  await expect(page.getByText(traceId)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Replay" })).toBeVisible();

  await page.getByRole("button", { name: /^audit$/ }).click();
  await expect(page.getByText('"traceId"')).toBeVisible();

  await page.getByRole("button", { name: /^graph$/ }).click();
  await expect(page.locator(".react-flow")).toBeVisible();

  const [asOfInput, compareInput] = await page.locator('input[type="datetime-local"]').all();
  await asOfInput.fill("2030-01-01T00:00");
  await compareInput.fill("2030-01-02T00:00");

  await page.keyboard.press("Control+K");
  await expect(page.getByText("Command Palette")).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();
});
