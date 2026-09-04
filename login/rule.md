## 目标
确认小红书登录态可用。

## 角色
用户 / 自动化脚本

## 触发条件
每轮主流程开始时。

## 主流程
1. 运行 `npm run login`。
2. 脚本用 Google Chrome 打开 `https://www.rednote.com/`。
3. 检测到用户信息后写入 `login/status.json`。

## 分支条件
- 仅使用网页端。

## 异常处理
- 未检测到用户信息时，由用户在 Chrome 完成登录。
- 页面无法打开时报告并重试。

## 结束条件
检测到用户信息，且 `login/status.json` 中 `ok` 为 `true`。
