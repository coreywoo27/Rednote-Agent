import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { HOME_URL, ROOT, openBrowser } from "../lib/xhs.mjs";

const context = await openBrowser();
const statusPath = path.join(ROOT, "login", "status.json");

async function saveStatus(status) {
  await mkdir(path.dirname(statusPath), { recursive: true });
  await writeFile(statusPath, `${JSON.stringify(status, null, 2)}\n`);
}

try {
  const page = context.pages()[0] || await context.newPage();
  await saveStatus({
    ok: false,
    checkedAt: new Date().toISOString(),
    reason: "未检测到用户信息"
  });
  await page.goto(HOME_URL, { waitUntil: "domcontentloaded", timeout: 60_000 });

  console.log("正在检测 RedNote 用户信息；如未登录，请在 Google Chrome 中完成登录。");
  const userInfoHandle = await page.waitForFunction(() => {
    const userInfo = window.__INITIAL_STATE__?.user?.userInfo;
    return userInfo?.userId || userInfo?.redId ? userInfo : false;
  }, undefined, { timeout: 300_000 });
  const userInfo = await userInfoHandle.jsonValue();

  await saveStatus({
    ok: true,
    checkedAt: new Date().toISOString(),
    url: page.url(),
    userInfo
  });
  console.log(`登录成功：${userInfo.nickname || userInfo.nickName || userInfo.redId || userInfo.userId}`);
} catch (error) {
  await saveStatus({
    ok: false,
    checkedAt: new Date().toISOString(),
    reason: error.message
  });
  throw error;
} finally {
  await context.close();
}
