import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import {
  ROOT,
  clickText,
  firstVisible,
  hasFlag,
  openBrowser,
  option,
  sleep,
  waitForLogin
} from "../lib/xhs.mjs";

const inputPath = path.join(ROOT, "websurfing", "output", "posts.json");
const input = JSON.parse(await readFile(inputPath, "utf8"));
const target = option("--url", input.posts?.[0]?.url || "");
const message = option("--text", "这个思路很清楚，尤其是先跑通小闭环再持续优化，值得试试。🌱");
const send = hasFlag("--send");
if (!target) throw new Error("没有可评论的帖子，请先运行 websurfing/run.mjs");

const context = await openBrowser();
try {
  const page = context.pages()[0] || await context.newPage();
  await page.goto(target, { waitUntil: "domcontentloaded", timeout: 60_000 });
  await waitForLogin(page);
  await sleep(page);

  const editor = await firstVisible(page, [
    'textarea[placeholder*="评论"]',
    'input[placeholder*="评论"]',
    '[contenteditable="true"]'
  ], 2500);
  if (!editor) throw new Error("未找到评论输入框，请检查页面结构");
  await editor.fill(message);

  if (!send) {
    console.log(`评论已填入但未发送：${message}`);
    console.log("确认内容后加 --send 执行发送。");
    process.exitCode = 2;
  } else {
    const clicked = await clickText(page, ["发送", "Send"], 2500);
    if (!clicked) throw new Error("未找到发送按钮");
    await sleep(page);
    const resultPath = path.join(ROOT, "comment", "result.json");
    await mkdir(path.dirname(resultPath), { recursive: true });
    await writeFile(resultPath, `${JSON.stringify({
      ok: true,
      sentAt: new Date().toISOString(),
      url: target,
      text: message
    }, null, 2)}\n`);
    console.log("评论已发送。");
  }
} finally {
  await context.close();
}
