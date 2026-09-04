import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import {
  HOME_URL,
  ROOT,
  clickText,
  firstVisible,
  metricToNumber,
  openBrowser,
  option,
  sleep,
  waitForLogin
} from "../lib/xhs.mjs";

const keyword = option("--keyword", process.argv[2] && !process.argv[2].startsWith("--") ? process.argv[2] : "AI运营");
const limit = Number(option("--limit", "5"));
const outputDir = path.join(ROOT, "websurfing", "output");
const context = await openBrowser();

function looksRecent(text = "") {
  return /刚刚|分钟[前内]?|小时[前内]?|今天|Yesterday|minute|hour/i.test(text);
}

try {
  const page = context.pages()[0] || await context.newPage();
  await page.goto(HOME_URL, { waitUntil: "domcontentloaded", timeout: 60_000 });
  await waitForLogin(page);
  const searchInput = await firstVisible(page, [
    'input[placeholder*="搜索"]',
    'input[type="search"]',
    'input[placeholder*="Search" i]'
  ], 3000);
  if (!searchInput) {
    await mkdir(outputDir, { recursive: true });
    await page.screenshot({ path: path.join(outputDir, "debug.png"), fullPage: true });
    await writeFile(path.join(outputDir, "debug.txt"), await page.locator("body").innerText());
    throw new Error("未找到搜索框，现场已保存到 websurfing/output/debug.*");
  }
  await searchInput.fill(keyword);
  await searchInput.press("Enter");
  await page.waitForTimeout(5000);
  await sleep(page);

  await clickText(page, ["筛选", "Filter"]);
  const dayFilter = await clickText(page, ["一天内", "近一天", "24小时内", "Past 24 hours"]);
  if (!dayFilter) await clickText(page, ["最新", "Newest"]);

  for (let i = 0; i < 4; i += 1) {
    await page.mouse.wheel(0, 900);
    await sleep(page, 500, 1100);
  }

  const cards = await page.locator('a[href*="/explore/"], a[href*="/discovery/item/"]').evaluateAll((nodes) =>
    nodes.slice(0, 60).map((node) => ({
      url: node.href,
      cardText: (node.innerText || node.parentElement?.innerText || "").trim()
    }))
  );
  const unique = [...new Map(cards.filter((item) => item.url).map((item) => [item.url, item])).values()];
  if (!unique.length) {
    await mkdir(outputDir, { recursive: true });
    await page.screenshot({ path: path.join(outputDir, "debug.png"), fullPage: true });
    await writeFile(path.join(outputDir, "debug.txt"), await page.locator("body").innerText());
    throw new Error("未找到帖子卡片，现场已保存到 websurfing/output/debug.*");
  }

  const details = [];
  for (const item of unique.slice(0, 30)) {
    const detail = await context.newPage();
    try {
      await detail.goto(item.url, { waitUntil: "commit", timeout: 45_000 });
      await detail.waitForLoadState("domcontentloaded", { timeout: 10_000 }).catch(() => {});
      await sleep(detail, 500, 1200);
      const extracted = await detail.evaluate(() => {
        const pickText = (selectors) => {
          for (const selector of selectors) {
            const value = document.querySelector(selector)?.textContent?.trim();
            if (value) return value;
          }
          return "";
        };
        const bodyText = document.body?.innerText || "";
        const time = bodyText.match(/(?:刚刚|\d+\s*(?:分钟|小时)前|今天\s*\d{1,2}:\d{2}|昨天\s*\d{1,2}:\d{2}|\d{1,2}-\d{1,2})/)?.[0] || "";
        return {
          title: document.querySelector('meta[property="og:title"]')?.content || pickText(["h1", ".title"]),
          text: pickText(["#detail-desc", ".note-content", ".desc"]) || document.querySelector('meta[name="description"]')?.content || "",
          published: time
        };
      });
      details.push({
        ...item,
        ...extracted,
        visibleMetric: metricToNumber(item.cardText),
        recent: Boolean(dayFilter) || looksRecent(extracted.published || item.cardText)
      });
    } catch (error) {
      console.warn(`跳过无法读取的帖子：${item.url}（${error.message}）`);
    } finally {
      await detail.close();
    }
  }

  const recent = details.filter((item) => item.recent);
  const pool = recent.length ? recent : details;
  const selected = pool.sort((a, b) => b.visibleMetric - a.visibleMetric).slice(0, limit);
  const result = {
    keyword,
    collectedAt: new Date().toISOString(),
    filter: dayFilter ? dayFilter : "未识别到时间筛选；按页面时间文本回退",
    ranking: "公开页面不显示浏览量时，使用卡片末尾可见热度数排序",
    count: selected.length,
    posts: selected
  };

  await mkdir(outputDir, { recursive: true });
  await writeFile(path.join(outputDir, "posts.json"), `${JSON.stringify(result, null, 2)}\n`);
  const markdown = selected.map((post, index) =>
    `## ${index + 1}. ${post.title || "无标题"}\n\n- 热度：${post.visibleMetric}\n- 时间：${post.published || "页面未显示"}\n- 链接：${post.url}\n\n${post.text || "未提取到正文"}`
  ).join("\n\n");
  await writeFile(path.join(outputDir, "posts.md"), `# ${keyword} 热门帖子\n\n${markdown}\n`);
  console.log(`已保存 ${selected.length} 篇帖子到 websurfing/output/`);
} finally {
  await context.close();
}
