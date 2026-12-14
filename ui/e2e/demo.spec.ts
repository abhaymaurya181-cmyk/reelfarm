import fs from "node:fs";
import { expect, test, type Page } from "@playwright/test";

// The recorded demo. Run it through scripts/record-demo.sh, which also runs
// scripts/demo.sh (node kill, scale-to-zero check, cost) next to it:
//   this test submits the job in the UI      -> writes its id to DEMO_JOB_FILE
//   demo.sh drives and checks the job        -> touches DEMO_DONE_FILE at the end
//   this test then shows Grafana for the run -> saves the video to DEMO_VIDEO
const env = process.env;
const FRAMES = env.DEMO_FRAMES ?? "100";
const GRAFANA = env.GRAFANA_URL ?? "http://localhost:3000";

test.skip(!env.DEMO_JOB_FILE, "run through scripts/record-demo.sh");
test.setTimeout(45 * 60_000);
test.use({ video: { mode: "on", size: { width: 1280, height: 800 } } });

const pause = (page: Page, s: number) => page.waitForTimeout(s * 1000);

async function waitForFile(path: string, minutes: number) {
  const end = Date.now() + minutes * 60_000;
  while (!fs.existsSync(path)) {
    if (Date.now() > end) throw new Error(`${path} never appeared`);
    await new Promise((r) => setTimeout(r, 1000));
  }
}

test("demo: 100 frames, a node dies, every frame done, back to zero", async ({ page }) => {
  const t0 = Date.now();

  // 1. Submit from the jobs page.
  await page.goto("/");
  await pause(page, 2);
  await page.locator('input[name="frame_end"]').fill(FRAMES);
  await pause(page, 1);
  await page.getByRole("button", { name: "Render" }).click();
  await page.waitForURL(/\/jobs\/[0-9a-f-]{36}$/);
  const id = page.url().split("/").pop()!;
  fs.writeFileSync(env.DEMO_JOB_FILE!, id);

  // 2. Watch the grid fill in (demo.sh kills a node part way).
  await expect
    .poll(async () => (await (await page.request.get(`/api/jobs/${id}`)).json()).status, {
      timeout: 40 * 60_000,
      intervals: [3_000],
    })
    .toBe("done");
  await pause(page, 3);

  // 3. What it cost.
  await page.getByText("Cost and carbon").scrollIntoViewIfNeeded();
  await page.mouse.wheel(0, 250);
  await pause(page, 6);
  await page.mouse.wheel(0, 400);
  await pause(page, 5);

  // 4. Grafana over the whole run, once workers are back to zero.
  await waitForFile(env.DEMO_DONE_FILE!, 15);
  // Local Grafana from `make up`; the password is generated into .env. The
  // session cookie lands in this browser context. (Basic auth was not accepted.)
  const login = await page.request.post(`${GRAFANA}/login`, {
    data: { user: "admin", password: env.GRAFANA_PASSWORD ?? "" },
  });
  expect(login.ok()).toBeTruthy();
  const to = Date.now() + 20_000;
  await page.goto(`${GRAFANA}/d/reelfarm/reelfarm?orgId=1&from=${t0 - 60_000}&to=${to}&kiosk`);
  await expect(page.getByText("Workers ready")).toBeVisible({ timeout: 30_000 });
  await pause(page, 8);
  for (let i = 0; i < 4; i++) {
    await page.mouse.move(640, 500);
    await page.mouse.wheel(0, 300);
    await pause(page, 2);
  }
  await pause(page, 6);

  await page.close();
  if (env.DEMO_VIDEO) await page.video()?.saveAs(env.DEMO_VIDEO);
});
