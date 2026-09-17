# xhs_corpus — RedNote (rednote.com) 评论 (comment + answer) 语料采集

从 RedNote 国际版(rednote.com)笔记评论区构建机器学习语料:每条**一级评论**作为 `input`,其下**确认直接回复该评论的每条子评论**单独作为 `output`,一对一条样本。

架构要点:

- **Playwright 真浏览器签名传输**:请求在 rednote.com 页面环境内发出,由站点自身的签名机制附加 `x-s`/`x-t` 等签名头,平台升级签名版本时无需改代码
- **SQLite 规则筛选后存储** + JSONL 语料导出,支持断点续爬与事后重新配对
- **风控对策**:单线程、随机 2–5s 间隔、461 立即停机冷却、406/-1 明确报错

> 仅限个人研究用途。请控制采集频率,勿对外分发原始数据或成品语料。

## 安装

```powershell
# Windows
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium   # 本仓库已执行过
```

```sh
# macOS / Linux
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
```

需要 Python 3.11+。

## 站点与传输说明(实测)

- 评论 API 基址为 `https://webapi.rednote.com`(国际版专用域,与国内版 edith 不同)。
- rednote.com 前端**未**给 `window.fetch`/XHR 挂签名拦截器,`auto` 传输策略探测后会锁定 `manual`(调页面内 `window._webmsxyw` 取签名,签名键为大写 `X-s`/`X-t`,已做大小写兼容)。
- `manual` 策略不带 `x-s-common` 头。若携带有效登录 Cookie 后仍被 406 拒绝,说明服务端还要求 `x-s-common` 或环境一致性校验,届时需要切换为"页面自然请求捕获"(harvest)方案。

## 准备数据

1. **Cookie**(`data/cookie.txt`):登录 rednote.com 网页版 → F12 开发者工具 → Network 面板 → 任一请求 → 请求头里的完整 `Cookie` 字符串(或 Application → Cookies 面板逐条复制)。必须包含 `web_session`、`a1`。也可用环境变量 `XHS_COOKIE` 或 `--cookie` 传入。
2. **笔记链接**(`data/notes.txt`):每行一个完整笔记链接,**从 rednote.com 浏览器地址栏复制**,需自带 `xsec_token` 参数;`xhslink.com` 短链也可,程序自动解析。`xsec_token` 有时效,收集后尽快爬取。裸 note_id 因缺少 token 无法使用。

## 使用

```powershell
# Windows
# 1. 校验 Cookie 与签名链路(建议首次必跑)
.venv\Scripts\python -m xhs_corpus validate

# 2. 抓取评论入库;可反复运行,自动断点续爬
.venv\Scripts\python -m xhs_corpus crawl

# 3. 导出 (comment, reply) 配对 JSONL
.venv\Scripts\python -m xhs_corpus export
```

```sh
# macOS / Linux
.venv/bin/python -m xhs_corpus validate
.venv/bin/python -m xhs_corpus crawl
.venv/bin/python -m xhs_corpus export
```

导出样本格式(`data/corpus.jsonl`,每行一个 JSON):

```json
{
  "input": "这个怎么弄?",
  "output": "先做A再做B",
  "note_id": "…",
  "root_comment_id": "…",
  "reply_id": "…",
  "reply_to_comment_id": null,
  "input_like_count": 12,
  "reply_like_count": 3,
  "reply_time": 1700000100000,
  "reply_ip_location": "广东"
}
```

采集与导出均执行 [评论采集规则](comment_rules.md)：正文含 `@`/`＠` 或无法确认直接回复根评论的内容不采集。默认还过滤纯表情/无文字评论与长度 < 2 的样本,并精确去重 (input, output) 对(导出日志会给统计)。如需重新配对(如多轮对话结构),SQLite `comments` 表存有原始 JSON,可自行处理。

## 配置

复制 `config.example.toml` 为 `config.toml` 后按需修改;不创建该文件则全部使用默认值。常用项:请求间隔 `interval_min/max`(宁慢勿快)、`headless`(排查风控时设为 `false` 人工观察)、`transport`(`auto` 即可,异常时可固定为 `fetch`/`xhr`/`manual`)。

## 常见问题

| 现象 | 含义与处理 |
|---|---|
| `461 风控` | 请求过频或账号被标记。等 5–10 分钟再运行 crawl(断点续爬),期间勿高频重试 |
| `406 签名校验失败` | 浏览器环境与 Cookie 的 `a1`/UA 不一致,重跑 validate;仍失败则更新 Cookie。若带有效 Cookie 仍 406,可能服务端要求 `x-s-common`(见"站点与传输说明") |
| `code=-1` / 响应非 JSON | Cookie 失效或未登录,重新复制完整 Cookie |
| 抓到的回复少于页面显示 | 平台游标不稳定所致;程序有空页保险丝。可重新运行 crawl 补漏(按主键去重) |
| 短链解析失败 | 网络问题或链接失效,换完整链接 |

## 测试

```powershell
# Windows
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest tests -v
```

```sh
# macOS / Linux
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -v
```

单测全部为离线 fixture,不发真实请求。拿到 Cookie 后建议先对一个笔记链接跑 `crawl` 冒烟。

## 目录结构

```
xhs_corpus/        # 源码:config 链接解析 parser 存储 签名传输 客户端 调度 导出 CLI
data/notes.txt     # 你的笔记链接列表
data/cookie.txt    # 你的 Cookie(自行创建)
data/xhs.db        # SQLite 原始数据(生成)
data/corpus.jsonl  # 语料输出(生成)
tests/             # 离线单测
```

## 从已登录 Chrome 捕获 50 组训练样本

独立浏览器加载或签名校验失败时，可用 Computer Use 在已登录 Chrome 的推荐页打开帖子，在 DevTools → Network 中筛选 `/comment/`，展开回复并导出 **Export HAR (sanitized)**。按批导入，每批后检查有效数量，达到 50 后停止展开和记录：

```sh
.venv/bin/python run_training.py --har data/training_run/comments-03.har data/training_run/comments-04.har --limit 50
.venv/bin/python -m xhs_corpus export --db data/training_run/xhs.db --out data/training_data.jsonl
```

导入脚本复用原解析、SQLite 和导出逻辑，支持 HAR 的 base64 响应及重复导入；不足目标时退出码为 2，达到目标为 0。每条回复写入后计算过滤、去重后的数量，达到上限立即停止入库。纯内置表情编码（如 `[笑哭R]`）也会过滤。数据库可保留纯表情、过短或重复文本，但不入库含 @ 或回复关系不合格的评论；`training_data.jsonl` 只含有效配对；统计见同目录 `training_data.summary.json`。HAR 不要提交到公开仓库。

### 每篇 50 组，累计 500 组

继续采集时将此前的 50 组作为第一篇保留，后续每批 HAR 导入使用同一个数据库，并同时指定总量和每帖上限：

```sh
.venv/bin/python run_training.py --har data/training_500/post10-c.har --db data/training_500/xhs.db --out data/training_data.jsonl --limit 500 --per-note 50
```

`--har` 换成刚导出的文件。每批导入后查看 `Per post`：单篇达到 50 后切换到下一篇，累计 500 后停止网络记录。本次结果为 10 篇 × 50 组；合并文件是 `data/training_data.jsonl`，分帖文件在 `data/training_500/by_note/`，来源和校验统计在 `data/training_data.summary.json`。
