import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import {
  ROOT,
  clickText,
  firstVisible,
  hasFlag,
  openBrowser,
  sleep,
  waitForLogin
} from "../lib/xhs.mjs";

const draftPath = path.join(ROOT, "upload", "draft.md");
const draft = await readFile(draftPath, "utf8");
const lines = draft.trim().split("\n");
const title = lines.shift().replace(/^#\s*/, "").trim();
const body = lines.join("\n").trim();
const publish = hasFlag("--publish");
const creatorUrl = process.env.XHS_CREATOR_URL || "https://creator.xiaohongshu.com/publish/publish";

const context = await openBrowser();
try {
  const page = context.pages()[0] || await context.newPage();
  await page.goto(creatorUrl, { waitUntil: "domcontentloaded", timeout: 60_000 });
  await waitForLogin(page);
  await sleep(page);
  await clickText(page, ["写文字", "文字", "Text"]);
  await sleep(page, 400, 900);

  const titleInput = await firstVisible(page, [
    'input[placeholder*="标题"]',
    'textarea[placeholder*="标题"]',
    'input[placeholder*="title" i]'
  ], 2500);
  const bodyInput = await firstVisible(page, [
    'textarea[placeholder*="正文"]',
    'textarea[placeholder*="内容"]',
    '[contenteditable="true"]'
  ], 2500);
  if (!titleInput || !bodyInput) throw new Error("未找到标题或正文输入框，请检查是否已进入“写文字”模式");
  await titleInput.fill(title.slice(0, 20));
  await bodyInput.fill(body);

  if (!publish) {
    console.log(`帖子已填入但未发布：${title}`);
    console.log("确认内容后加 --publish 执行发布。");
    process.exitCode = 2;
  } else {
    await clickText(page, ["下一步", "Next"]);
    await sleep(page);
    const clicked = await clickText(page, ["发布", "Publish"], 3000);
    if (!clicked) throw new Error("未找到发布按钮");
    await sleep(page, 1000, 2000);
    const resultPath = path.join(ROOT, "upload", "result.json");
    await mkdir(path.dirname(resultPath), { recursive: true });
    await writeFile(resultPath, `${JSON.stringify({
      ok: true,
      publishedAt: new Date().toISOString(),
      title,
      body
    }, null, 2)}\n`);
    console.log("帖子已发布。");
  }
} finally {
  await context.close();
}
