import { expect, test } from "@playwright/test";

// Submit → render → done, through the browser, like a user would.
test("submit a 2-frame job and see it finish with thumbnails and cost", async ({ page }) => {
  await page.goto("/");
  await page.locator('input[name="frame_end"]').fill("2");
  // The render-time model estimates before we submit (ML-3).
  await expect(page.getByLabel("Estimate")).toContainText("2 frames", { timeout: 15_000 });
  await page.getByRole("button", { name: "Render" }).click();
  await page.waitForURL(/\/jobs\/[0-9a-f-]{36}$/);
  const id = page.url().split("/").pop();

  // Same data the page polls; workers may need to start from zero first.
  await expect
    .poll(async () => (await (await page.request.get(`/api/jobs/${id}`)).json()).status, {
      timeout: 4 * 60_000,
      intervals: [2_000],
    })
    .toBe("done");

  await expect(page.locator(`img[src*="/frames/1/image"]`)).toBeVisible();
  // ... and the job page compares that estimate with what it took.
  await expect(page.getByText(/Estimated .* took /)).toBeVisible();
  await expect(page.getByText("Cost and carbon")).toBeVisible();
  // The final cost includes every frame (it once stopped polling one frame early).
  await expect(page.getByText("2 frames", { exact: true })).toBeVisible();
  // Browser can reach only the allowlisted API paths.
  expect((await page.request.get("/api/metrics")).status()).toBe(404);
});
