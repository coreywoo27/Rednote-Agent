# 框架验证记录

验证日期：2026-10-02（Asia/Shanghai）。

## 已验证

- Python 3.12.14、Node.js v26.7.0。
- LangGraph 1.2.12、langchain-openai 1.6.7、curl_cffi 0.15.0；依赖版本见 `uv.lock`。
- `pytest -q`：56 项全部通过。
- Ruff 检查与格式检查通过。
- source distribution / wheel 构建成功，包内包含提示词与演示样例。
- `doctor`：原项目签名和 API 层导入成功，不触发网络请求。
- 离线闭环：3 篇合格样例、2 条草稿、1 次退出、0 条真实评论、0 次失败。
- 导出：`data/verification-decisions.jsonl`，包含决策与状态，不包含 Cookie 和 xsec_token。

行为测试覆盖浏览/评论上限、有限翻页、规则过滤、同一数据库去重、草稿/发布隔离、
逐篇消息隔离、JSON 校验、低置信度与长度限制、模型失败熔断、风控与认证失败、
HTTP 非 JSON 风控响应、未知发布响应、原子占用、发布前记录、Ctrl-C 与资源释放。
兼容模型接口测试使用 HTTP MockTransport，并实际经过 LangChain / SDK 的请求构造和响应解析。

## 当前环境限制

- 未配置本项目 `COOKIES` 与 `AI_API_KEY`，未读取其他项目凭证。
- 未使用真实账号验证推荐、详情或发布；发布只做接口契约与异常模拟测试。
- 未安装可选 HF 推理依赖、下载模型权重或执行微调；本地 HF 后端未做完整推理实测。
- 当前 `read_comment` 缺少 `apis/xhs_pc_login_apis.py`，扫码与短信登录不可用。
  Cookie 登录可复用现有完整模块；在线有效性仍取决于账号 Cookie 和平台当前接口。
- 无浏览器生命周期；会话关闭不等于服务端账号注销。API 后端也不能保证强制清空服务端缓存。
