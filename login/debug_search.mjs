import { openBrowser, sleep } from "../lib/xhs.mjs";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const context = await openBrowser();
const page = context.pages()[0] || await context.newPage();
await page.goto("https://www.rednote.com/", { waitUntil: "domcontentloaded", timeout: 60_000 });
await page.waitForTimeout(3000);

const bodyText = await page.locator("body").innerText().catch(() => "");
console.log("=== 首页状态 ===");
console.log("URL:", page.url());
console.log("前500字:", bodyText.slice(0, 500));

// Try to click search box and type
const searchInput = page.locator("#search-input").first();
const visible = await searchInput.isVisible({ timeout: 3000 }).catch(() => false);
console.log("\n搜索框可见:", visible);
if (visible) {
  await searchInput.fill("AI运营");
  await searchInput.press("Enter");
  await page.waitForTimeout(5000);
  console.log("搜索后 URL:", page.url());
  const afterText = await page.locator("body").innerText().catch(() => "");
  console.log("搜索后前300字:", afterText.slice(0, 300));
  await mkdir(path.join(ROOT, "websurfing", "output"), { recursive: true });
  await page.screenshot({ path: path.join(ROOT, "websurfing", "output", "search_test.png"), fullPage: true });
}

await context.close();
