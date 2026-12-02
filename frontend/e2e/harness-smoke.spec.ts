import { expect, test, type Page, type Route } from "@playwright/test";

const runId = "run_playwright_smoke";
const caseId = "case_playwright_smoke";
const timestamp = "2026-08-04T00:00:00Z";

const projection = {
  run_id: runId,
  case_id: caseId,
  scenario_id: "real_case_v0",
  status: "completed",
  current_stage: "evidence",
  artifacts: [],
  evidence: [],
  claims: [],
  decision: null,
  gate: null,
  human_tasks: [],
};

const events = [
  {
    event_id: "evt_playwright_001",
    run_id: runId,
    sequence: 1,
    event_type: "run_created",
    payload: {},
    artifact_refs: [],
    actor: "api",
    timestamp,
    idempotency_key: "smoke-run-created",
  },
  {
    event_id: "evt_playwright_002",
    run_id: runId,
    sequence: 2,
    event_type: "run_completed",
    payload: {},
    artifact_refs: [],
    actor: "worker",
    timestamp,
    idempotency_key: "smoke-run-completed",
  },
];

const fulfillJson = async (route: Route, body: unknown, status = 200) => {
  await route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
};

async function mockHarnessApi(page: Page) {
  await page.route("**/api/v1/cases", async (route) => {
    if (route.request().method() !== "POST") {
      await route.fallback();
      return;
    }
    await fulfillJson(route, { case_id: caseId }, 201);
  });

  await page.route("**/api/v1/runs", async (route) => {
    if (route.request().method() !== "POST") {
      await route.fallback();
      return;
    }
    await fulfillJson(route, { run_id: runId }, 201);
  });

  await page.route(`**/api/v1/runs/${runId}`, async (route) => {
    await fulfillJson(route, projection);
  });

  await page.route(`**/api/v1/runs/${runId}/events`, async (route) => {
    await fulfillJson(route, events);
  });

  await page.route(`**/api/v1/runs/${runId}/artifacts`, async (route) => {
    await fulfillJson(route, []);
  });

  await page.route(`**/api/v1/runs/${runId}/events/stream`, async (route) => {
    await route.fulfill({
      status: 200,
      headers: {
        "Cache-Control": "no-cache",
        "Content-Type": "text/event-stream",
      },
      body: "event: stream_end\ndata: {}\n\n",
    });
  });
}

test("Harness smoke renders and creates a run", async ({ page }) => {
  await mockHarnessApi(page);
  await page.goto("?surface=harness&mode=operator");

  await expect(page.getByText("PathFinder · 智能运行台 1.0")).toBeVisible();
  await expect(page.getByLabel("演练场景")).toBeVisible();
  await expect(page.getByRole("button", { name: "开始案例演练" })).toBeVisible();
  await expect(page.getByText("查看运行投影", { exact: false })).toBeVisible();
  await expect(page.getByText("运行时间线", { exact: false })).toBeVisible();

  await page.getByRole("button", { name: "开始案例演练" }).click();
  await expect(page.locator(".harness-status")).toHaveText(/已完成/, { timeout: 10_000 });
  await expect(page.locator(".projection-row").filter({ hasText: "运行状态" }).locator("strong")).toHaveText("已完成", { timeout: 10_000 });
  await expect(page.getByRole("list").getByText("创建运行", { exact: true })).toBeVisible();
  await expect(page.getByText("运行完成", { exact: true })).toBeVisible();
  await expect(page.getByText(runId, { exact: true })).toBeVisible();
});
