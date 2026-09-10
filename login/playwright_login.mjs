import { openBrowser } from "../lib/xhs.mjs";

const context = await openBrowser();
const page = context.pages()[0] || await context.newPage();
await page.goto("https://www.rednote.com/", { waitUntil: "domcontentloaded", timeout: 60_000 });
console.log("浏览器已打开 rednote.com");
console.log("请在浏览器中完成扫码登录");
console.log("登录成功后按 Ctrl+C（macOS 终端同样适用）关闭此脚本，登录状态会保存在 .xhs-profile");
console.log("等待登录中...");
console.log("");

// Poll for login: check that login prompts are GONE
  const deadline = Date.now() + 300_000; // 5 minutes
  while (Date.now() < deadline) {
    await page.waitForTimeout(3000);
    const bodyText = await page.locator("body").innerText().catch(() => "");
    const hasLoginPrompt = /登录后推荐更懂你的笔记|登录后查看搜索结果|使用小红书扫码登录/.test(bodyText);
    if (!hasLoginPrompt) {
      console.log("\n✅ 登录成功！（登录提示已消失）");
      break;
    }
    process.stdout.write(".");
  }
  if (Date.now() >= deadline) {
    console.log("\n❌ 等待登录超时（5 分钟），请重新运行此脚本。");
  }
  await context.close();
console.log("浏览器已关闭，登录状态已保存到 .xhs-profile");

