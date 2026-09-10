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

function looksRecent(text = "", maxDays = 1) {
  // 相对时间
  if (/刚刚|分钟[前内]?|小时[前内]?|今天|Yesterday|昨天|minute|hour/i.test(text)) return true;
  // 解析日期 "MM-DD" 或 "YYYY-MM-DD"
  const now = new Date();
  const dateMatch = text.match(/(?:(\d{4})-)?(\d{1,2})-(\d{1,2})/);
  if (dateMatch) {
    const year = dateMatch[1] ? parseInt(dateMatch[1]) : now.getFullYear();
    const month = parseInt(dateMatch[2]) - 1;
    const day = parseInt(dateMatch[3]);
    const postDate = new Date(year, month, day);
    const diffDays = (now - postDate) / (1000 * 60 * 60 * 24);
    return diffDays <= maxDays && diffDays >= 0;
  }
  return false;
}

try {
  const page = context.pages()[0] || await context.newPage();
  await page.goto(HOME_URL, { waitUntil: "domcontentloaded", timeout: 60_000 });
  await waitForLogin(page);
  let searchInput = await firstVisible(page, [
    '#search-input',
    'input.search-input',
    'input[placeholder*="explore" i]',
    'input[placeholder*="搜索"]',
    'input[type="search"]',
    'input[placeholder*="Search" i]'
  ], 3000);
  if (!searchInput) {
    const trigger = page.locator(
      'div[class*="search" i], span[class*="search" i], button[class*="search" i]'
    ).filter({ hasText: /搜索|search|Search/i }).first();
    if (await trigger.isVisible({ timeout: 2000 }).catch(() => false)) {
      await trigger.click();
      await sleep(page, 500, 1000);
      searchInput = await firstVisible(page, [
        '#search-input',
        'input.search-input',
        'input[placeholder*="explore" i]',
        'input[placeholder*="搜索"]',
        'input[type="search"]',
        'input[placeholder*="Search" i]',
        'input'
      ], 3000);
    }
  }

  if (!searchInput) {
    await mkdir(outputDir, { recursive: true });
    await page.screenshot({ path: path.join(outputDir, "debug.png"), fullPage: true });
    await writeFile(path.join(outputDir, "debug.txt"), await page.locator("body").innerText());
    const debugHtml = await page.evaluate(() => document.querySelector("header, nav, [class*='header'], [class*='nav']")?.outerHTML || document.body.innerHTML.slice(0, 10000));
    await writeFile(path.join(outputDir, "debug.html"), debugHtml);
    throw new Error("未找到搜索框，现场已保存到 websurfing/output/debug.*");
  }
  await searchInput.fill(keyword);
  await searchInput.press("Enter");
  await page.waitForTimeout(5000);
  await sleep(page);

  // 检查搜索是否生效：URL 应跳转到搜索结果页
  const currentUrl = page.url();
  const isSearchPage = /search_result|\/search/.test(currentUrl);
  if (!isSearchPage) {
    const bodyAfterSearch = await page.locator("body").innerText().catch(() => "");
    await mkdir(outputDir, { recursive: true });
    await page.screenshot({ path: path.join(outputDir, "login_prompt.png"), fullPage: true });
    await writeFile(path.join(outputDir, "login_prompt.txt"),
      `URL: ${currentUrl}\n\n${bodyAfterSearch.slice(0, 3000)}`);
    throw new Error(
      `搜索未生效（URL 未跳转到搜索页：${currentUrl}）。可能原因：未登录或搜索权限不足。` +
      "请先运行 npm run login 完成登录后重试。（现场已保存到 websurfing/output/login_prompt.*）"
    );
  }

  // 等搜索结果加载，保存调试信息
  await page.waitForTimeout(3000);
  await mkdir(outputDir, { recursive: true });
  const pageUrl = page.url();
  const pageText = await page.locator("body").innerText();
  await writeFile(path.join(outputDir, "filter_debug.txt"),
    `URL: ${pageUrl}\n\n${pageText.slice(0, 3000)}`);
  await writeFile(path.join(outputDir, "filter_debug.html"),
    await page.evaluate(() => document.body.innerHTML));

  // 尝试点击筛选按钮
  await clickText(page, ["筛选", "Filter"]);
  const dayFilter = await clickText(page, ["一天内", "近一天", "24小时内", "Past 24 hours"]);
  if (!dayFilter) await clickText(page, ["最新", "Newest"]);

  for (let i = 0; i < 4; i += 1) {
    await page.mouse.wheel(0, 900);
    await sleep(page, 500, 1100);
  }

  const cards = await page.locator('a[href*="/explore/"], a[href*="/discovery/item/"], a[href*="/search_result/"]').evaluateAll((nodes) =>
    nodes.slice(0, 60).map((node) => ({
      url: node.href,
      cardText: (node.innerText || node.parentElement?.innerText || "").trim(),
      parentHTML: node.parentElement?.outerHTML?.slice(0, 3000) || ""
    }))
  );

  // 修复 xsec_token 缺失：href 可能被截断，从父元素 HTML 中提取完整链接
  const fixUrl = (item) => {
    if (/[?&]xsec_token=/.test(item.url)) return item.url;
    const match = item.parentHTML?.match(/(?:https?:\/\/www\.rednote\.com)?(\/search_result\/[^"\s<>?]+\?[^"\s<>]+)/);
    if (match) {
      const query = match[1].replace(/&amp;/g, "&");
      return `https://www.rednote.com${query}`;
    }
    return item.url;
  };

  const normalized = cards.filter((item) => item.url).map((item) => ({ ...item, url: fixUrl(item) }));
  // 按笔记 ID 去重（同一笔记可能以有无 token 两种 URL 出现）
  const noteKey = (url) => url.match(/(?:\/explore\/|\/discovery\/item\/|\/search_result\/)([a-f0-9]+)/)?.[1] || url;
  const unique = [...new Map(normalized.map((item) => [noteKey(item.url), item])).values()];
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
        recent: Boolean(dayFilter) || looksRecent(extracted.published || item.cardText, 1)
      });
    } catch (error) {
      console.warn(`跳过无法读取的帖子：${item.url}（${error.message}）`);
    } finally {
      await detail.close();
    }
  }

  // 关键词相关性过滤：标题或正文包含关键词关键词的帖子优先
  const kw = keyword.trim().toLowerCase();
  const isRelevant = (post) => {
    if (!kw) return true;
    const haystack = `${post.title || ""} ${post.text || ""}`.toLowerCase();
    return kw.split(/\s+/).some((word) => word && haystack.includes(word));
  };

  const relevant = details.filter((item) => isRelevant(item));
  const recent = relevant.length ? relevant.filter((item) => item.recent) : details.filter((item) => item.recent);
  let pool = recent.length ? recent : (relevant.length ? relevant : details);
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
