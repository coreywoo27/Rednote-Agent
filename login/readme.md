# Rednote 登录

使用 codex-computer-use（当前工具为 `cua_repl`）操作已有 Chrome：新建标签页 → 点击 `rednote` 快捷方式 → 检查导航栏“我”的个人主页链接。

前提：Codex 已启用 Computer Use 并可访问 Chrome；Chrome 新标签页已有指向 `https://www.rednote.com/` 的 `rednote` 快捷方式。

在 Codex 中让智能体执行 `login/rule.md`。具体调用如下（第一行需单独执行并阅读工具返回；模块路径换成项目绝对路径）：

```js
var chrome = await cua.getApp("com.google.Chrome");
```

```js
var login = await import("file:///你的项目路径/login/run.mjs");
nodeRepl.write(await login.runLogin(chrome));
```

返回 `pending` 时，等待页面加载或在 Chrome 完成扫码，再运行 `nodeRepl.write(await login.checkLogin(chrome))`。只有 `ok: true` 才表示登录成功。结果写入已被 Git 忽略的 `login/status.json`，窗口保持打开。

`npm run login` 仅打印包含本机路径的调用说明并以非零状态退出；实际登录必须在 `cua_repl` 中执行。无需安装名为 `codex-computer-use` 的 npm 包。

其他模块仍使用 Playwright 的 `.xhs-profile`，与此 Chrome 会话的登录态不共享。接口背景见 [Computer Use 官方文档](https://learn.chatgpt.com/docs/computer-use)。
