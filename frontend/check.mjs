import { chromium } from "playwright-core";
import { mkdir } from "node:fs/promises";
import bin from "@sparticuz/chromium";
await mkdir("../private/browser", { recursive: true });
const browser = await chromium.launch({
  args: bin.args,
  executablePath: await bin.executablePath(),
  headless: true,
});
try {
  const page = await browser.newPage({
    viewport: { width: 1280, height: 840 },
  });
  page.setDefaultTimeout(70000);
  page.on("pageerror", console.log);
  await page.goto("http://127.0.0.1:8501/");
  await page.getByText("First visit?", { exact: false }).click();
  await page.locator("[name=username]").fill("tester" + Date.now());
  await page.locator("[name=password]").fill("trial-" + Date.now());
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByText("Commerce overview").waitFor();
  await page.screenshot({ path: "../private/browser/overview.png" });
  await page.getByText("Delivery rate by state").click();
  await page.getByText("SQL & checks").first().click();
  await page.locator("pre").waitFor();
  for (const format of ["PDF", "CSV", "MD"]) {
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: format, exact: true }).click(),
    ]);
    console.log(download.suggestedFilename(), await download.failure());
  }
  await page
    .getByText("Compare revenue by state in 2017 vs 2018", { exact: true })
    .first()
    .click();
  await page
    .getByRole("columnheader", { name: "Change", exact: true })
    .waitFor();
  await page.getByText("SQL & checks").first().click();
  await page
    .getByText(/DELTA_CHECKED/)
    .first()
    .waitFor();
  await page.getByText("Dark mode").click();
  await page.setViewportSize({ width: 390, height: 840 });
  console.log(
    "Mobile width",
    await page.evaluate(() => document.documentElement.scrollWidth),
  );
  await page.screenshot({ path: "../private/browser/mobile.png" });
  await page.getByText("Evaluation", { exact: true }).click();
  await page.getByText("regression checks", { exact: false }).first().waitFor();
  console.log("Browser passed");
} finally {
  await browser.close();
}
