import { expect, test } from "@playwright/test";

test("family-facing planning flow uses progressive intake and keeps Harness silent", async ({ page }) => {
  const runId = "run_user_flow_smoke";

  await page.route("**/api/analyze", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        success: true,
        message: "分析完成",
        report: "已生成可复核的分析结果。",
        debug_logs: [],
        user_profile: null,
      }),
    });
  });
  await page.route("**/api/v1/cases", async (route) => {
    const payload = route.request().postDataJSON();
    expect(payload.inputs.model_prompt).toContain("PathFinder");
    expect(payload.inputs.prompt_version).toBe("pathfinder-user-background:v1");
    await route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ case_id: "case_user_flow_smoke" }) });
  });
  await page.route("**/api/v1/runs", async (route) => {
    await route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ run_id: runId }) });
  });
  await page.route(`**/api/v1/runs/${runId}`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        run_id: runId,
        case_id: "case_user_flow_smoke",
        scenario_id: "real_case_v0",
        status: "completed",
        artifacts: [],
        evidence: [],
        claims: [],
        human_tasks: [],
      }),
    });
  });

  await page.goto("?surface=harness");
  await expect(page.getByRole("heading", { name: "从资料开始，逐步形成一份适合你的志愿方案" })).toBeVisible();
  await expect(page.getByLabel("高考总分")).toBeVisible();
  await expect(page.getByText("当前方案", { exact: true })).toBeVisible();

  await page.getByLabel("高考总分").fill("620");
  await page.getByLabel("全省位次").fill("12000");
  await page.getByRole("button", { name: "下一步：填写偏好" }).click();
  await expect(page.getByRole("heading", { name: "偏好和边界" })).toBeVisible();
  await page.getByRole("button", { name: "跳过补充，先生成方案" }).click();

  await expect(page.locator(".harness-user-status")).toHaveCount(0);
  await expect(page.getByText("运行台")).toHaveCount(0);
});
