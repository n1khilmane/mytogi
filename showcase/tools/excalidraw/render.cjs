// Loads the render page in headless Chrome and prints window.RESULT as JSON.
const path = process.env.PLAYWRIGHT_CORE || "C:/Program Files/nodejs/node_modules/@playwright/cli/node_modules/playwright-core";
const { chromium } = require(path);
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe" });
  const page = await browser.newPage();
  page.on("pageerror", e => console.error(e.message));
  await page.goto("file:///" + process.argv[2].replace(/\\/g, "/"));
  await page.waitForFunction(() => window.RESULT, null, { timeout: 120000 });
  process.stdout.write(JSON.stringify(await page.evaluate(() => window.RESULT)));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
