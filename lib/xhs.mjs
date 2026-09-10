import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const HOME_URL = process.env.XHS_HOME_URL || "https://www.rednote.com/";

export function hasFlag(name) {
  return process.argv.includes(name);
}

export function option(name, fallback = "") {
  const prefix = `${name}=`;
  const found = process.argv.find((value) => value.startsWith(prefix));
  return found ? found.slice(prefix.length) : fallback;
}

export async function openBrowser() {
  const profile = path.join(ROOT, ".xhs-profile");
  await mkdir(profile, { recursive: true });
  const launchOptions = {
    headless: false,
    viewport: null,
    args: ["--start-maximized"]
  };
  if (process.env.XHS_BROWSER_CHANNEL) {
    return chromium.launchPersistentContext(profile, {
      ...launchOptions,
      channel: process.env.XHS_BROWSER_CHANNEL
    });
  }
  try {
    return await chromium.launchPersistentContext(profile, {
      ...launchOptions,
      channel: "chrome"
    });
  } catch (error) {
    console.warn(`系统 Chrome 启动失败（${error.message.split("\n")[0]}），回退到 Playwright 内置 Chromium。`);
    return chromium.launchPersistentContext(profile, launchOptions);
  }
}

export async function sleep(page, min = 700, max = 1600) {
  const delay = Math.floor(min + Math.random() * (max - min));
  await page.waitForTimeout(delay);
}

export async function clickText(page, labels, timeout = 1800) {
  for (const label of labels) {
    const locator = page.getByText(label, { exact: true }).first();
    try {
      if (await locator.isVisible({ timeout })) {
        await locator.click();
        return label;
      }
    } catch {
      // 尝试下一个兼容文案。
    }
  }
  return null;
}

export async function firstVisible(page, selectors, timeout = 1200) {
  for (const selector of selectors) {
    const locator = page.locator(selector).first();
    try {
      if (await locator.isVisible({ timeout })) return locator;
    } catch {
      // 尝试下一个兼容选择器。
    }
  }
  return null;
}

export async function waitForLogin(page, timeoutMs = 300_000) {
  const labels = ["登录", "Log in", "Sign in"];
  const isLoginVisible = async () => {
    for (const label of labels) {
      const matches = page.getByText(label, { exact: true });
      const count = await matches.count();
      for (let index = 0; index < count; index += 1) {
        try {
          if (await matches.nth(index).isVisible({ timeout: 500 })) return true;
        } catch {
          // 页面可能仍在加载。
        }
      }
    }
    return false;
  };

  if (!(await isLoginVisible())) return;
  console.log("检测到登录页，请在打开的浏览器中完成登录。");
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    await page.waitForTimeout(1500);
    if (!(await isLoginVisible())) return;
  }
  throw new Error("登录等待超时（5 分钟）");
}

export function metricToNumber(text = "") {
  const normalized = text.replaceAll(",", "").trim();
  const matches = [...normalized.matchAll(/(\d+(?:\.\d+)?)\s*(万|w|W)?/g)];
  if (!matches.length) return 0;
  const [, number, unit] = matches.at(-1);
  return Number(number) * (unit ? 10_000 : 1);
}
