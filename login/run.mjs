import { mkdir, writeFile } from "node:fs/promises";
import { fileURLToPath, pathToFileURL } from "node:url";
import path from "node:path";

const statusPath = fileURLToPath(new URL("./status.json", import.meta.url));
const site = /^(?:https:\/\/)?(?:www\.)?(?:rednote\.com|xiaohongshu\.com)(?:\/|$)/i;

// Only inspect the active document, excluding bookmarks and other tabs.
function documentLines(state) {
  const lines = state.split("\n");
  const start = lines.findIndex((line) => /^\s*\d+ (?:HTML 内容|web area) /i.test(line));
  if (start < 0) return [];
  const indent = lines[start].search(/\S/);
  const end = lines.findIndex((line, index) =>
    index > start && /^\s*\d+ /.test(line) && line.search(/\S/) <= indent
  );
  return lines.slice(start, end < 0 ? undefined : end);
}

function links(lines) {
  return lines.flatMap((line) => {
    const match = line.match(/^\s*(\d+) (?:link|链接) (?:Description: )?(.+?), Value: (\S+)\s*$/i);
    return match ? [{ index: Number(match[1]), label: match[2], url: match[3] }] : [];
  });
}

export function findShortcut(state) {
  const lines = documentLines(state);
  if (!/chrome:\/\/new-tab-page\//.test(lines[0] || "")) {
    throw new Error("当前页面不是 Chrome 新标签页，请检查 Chrome 的启动页设置。");
  }
  const matches = links(lines).filter(({ label, url }) => /^rednote$/i.test(label) && site.test(url));
  if (matches.length !== 1) {
    throw new Error("新标签页中未找到唯一的 rednote 快捷方式；请添加指向 https://www.rednote.com/ 的同名快捷方式后重试。");
  }
  return matches[0].index;
}

export function detectAccount(state) {
  const lines = documentLines(state);
  // A login button takes precedence over any stale account link.
  if (lines.some((line) => /^\s*\d+ (?:按钮|button|link|链接) (?:Description: )?(?:登录|Log in|Sign in)(?:,|$)/i.test(line))) {
    return null;
  }
  // Require the site's navigation list, not a feed author's profile link.
  for (let i = 0; i < lines.length; i += 1) {
    if (!/^\s*\d+ (?:内容列表|list)(?: |$)/i.test(lines[i])) continue;
    const indent = lines[i].search(/\S/);
    let end = i + 1;
    while (end < lines.length && lines[end].search(/\S/) > indent) end += 1;
    const nav = links(lines.slice(i + 1, end));
    if (!nav.some(({ label, url }) => /^(?:通知|Notifications)$/i.test(label) && site.test(url))) continue;
    const account = nav.find(({ label, url }) =>
      /^(?:我|Me|Profile)$/i.test(label) && site.test(url) && /\/user\/profile\/[a-z0-9]+(?:[/?#]|$)/i.test(url)
    );
    if (account) {
      const url = new URL(account.url.startsWith("https://") ? account.url : `https://${account.url}`);
      return { userId: url.pathname.split("/")[3], profileUrl: `${url.origin}${url.pathname}` };
    }
  }
  return null;
}

async function saveStatus(status) {
  const result = { ...status, method: "codex-computer-use", checkedAt: new Date().toISOString() };
  await mkdir(path.dirname(statusPath), { recursive: true });
  await writeFile(statusPath, `${JSON.stringify(result, null, 2)}\n`);
  return result;
}

async function recordState(state) {
  const account = detectAccount(state);
  return saveStatus(account ? {
    ok: true,
    state: "logged_in",
    url: new URL(account.profileUrl).origin + "/",
    userInfo: account
  } : {
    ok: false,
    state: "pending",
    reason: "尚未看到导航栏中的个人主页入口。页面加载完成或用户扫码登录后，调用 checkLogin(chrome) 重新检测。"
  });
}

// Run inside Codex's cua_repl session, with an App returned by cua.getApp().
export async function runLogin(chrome) {
  await saveStatus({ ok: false, state: "pending", reason: "正在打开新标签页" });
  try {
    await chrome.pressKey(process.platform === "darwin" ? "cmd+t" : "super+t");
    const state = await chrome.getAXState({ disableDiffing: true, emit: false });
    await chrome.click(findShortcut(state));
    return await checkLogin(chrome);
  } catch (error) {
    await saveStatus({ ok: false, state: "error", reason: error.message });
    throw error;
  }
}

export async function checkLogin(chrome) {
  try {
    return await recordState(await chrome.getAXState({ disableDiffing: true, emit: false }));
  } catch (error) {
    await saveStatus({ ok: false, state: "error", reason: error.message });
    throw error;
  }
}

if (typeof process !== "undefined" && process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url) {
  console.log(`此脚本需要 Codex 的 Computer Use（cua_repl）会话，普通 Node.js 无法直接控制浏览器。
先单独执行并阅读接口返回：
var chrome = await cua.getApp("com.google.Chrome");
再执行：
var login = await import(${JSON.stringify(import.meta.url)});
nodeRepl.write(await login.runLogin(chrome));
如果返回 pending，页面加载或扫码完成后执行：
nodeRepl.write(await login.checkLogin(chrome));`);
  process.exitCode = 1;
}
