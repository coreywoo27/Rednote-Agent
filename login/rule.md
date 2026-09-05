## 目标
使用 codex-computer-use 确认 Chrome 中的小红书登录态可用。

## 触发条件
每轮主流程开始时，在 Codex 的 Computer Use 会话中运行。

## 主流程
1. 用 `cua.getApp("com.google.Chrome")` 获取 Chrome，并阅读工具返回的接口说明。
2. 导入 `login/run.mjs`，调用 `runLogin(chrome)`。
3. 脚本用 `super+t` 打开新标签页，从当前无障碍树定位并点击 `rednote` 快捷方式。
4. 从页面导航栏的“我”个人主页链接确认账号，写入 `login/status.json`。
5. 保留浏览器和登录标签页，供后续 Computer Use 操作继续使用。

## 异常处理
- `pending` 表示页面仍在加载或尚未登录；由用户完成扫码等登录步骤后，调用 `checkLogin(chrome)` 再检测，不重复打开标签页。
- 快捷方式缺失、目标网址不匹配或接口报错时记录 `error` 并报告；修复后重新运行。
- 不读取网页内部状态、Cookie 或浏览器用户目录；不启动 Playwright 浏览器。

## 结束条件
页面导航栏出现本站个人主页入口，且 `login/status.json` 中 `ok` 为 `true`。
