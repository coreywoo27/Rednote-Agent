# xhs_corpus — RedNote (rednote.com) 帖子 + 高赞评论语料采集

从 RedNote 国际版(rednote.com)采集帖子内容与评论,构建机器学习语料:每帖一行 JSON(标题/正文/标签/图片 + 点赞最高的 K 条**一级评论**),主题通用。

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
2. **笔记链接**(`data/notes.txt`,可选):每行一个完整笔记链接,**从 rednote.com 浏览器地址栏复制**,需自带 `xsec_token` 参数;`xhslink.com` 短链也可,程序自动解析。`xsec_token` 有时效,收集后尽快爬取。裸 note_id 因缺少 token 无法使用。**不提供该文件时,crawl 直接从推荐流(homefeed)发现帖子**,响应自带每帖的 `xsec_token`,无需手动收集链接。

## 帖子详情、图片与高赞评论

除评论外,采集器还会(主题通用,不限"每日神评"):

- **帖子详情**:导航到笔记页解析 `__INITIAL_STATE__`(标题/正文/标签/图片列表/点赞数,DOM 兜底),存入 `note_meta` 表
- **图片下载**:每帖图片落盘到 `data/images/<note_id>/01.jpg…`(带 Referer,幂等跳过已存在文件,单图失败不中断),本地路径回填 `note_meta.image_list`(`download_images = false` 可关闭,此时保留原始 URL)
- **推荐流发现**:打开 `?channel_id=homefeed_recommend` 滚动加载,登记 `feed_limit` 篇帖子(与 notes.txt 叠加、去重)
- **harvest 兜底**:签名 API 被拒(406)时自动降级——在真实笔记页滚动,捕获 SPA 自己发出的评论响应(签名永不失效),一级评论采到 `3×top_k` 条封顶

导出每帖一行的 JSON(标题/正文/标签/图片路径 + 点赞最高的 K 条**一级评论**)。配置 `min_comment_likes` 可设评论点赞门槛(如 `1000` = 只导出爆款评论),帖子内容/图片不受影响、照常采集;`min_note_likes` 可设帖子门槛(如 `1000` = 只爬爆款帖,低赞帖在详情阶段直接跳过):

```powershell
.venv\Scripts\python -m xhs_corpus export --top-k 20
```

持续积累数据可用循环驱动(每轮 crawl+export,直到导出语料含目标条数合格评论,空轮自动冷却):

```sh
.venv/bin/python collect_until.py --target 100
```

```json
{
  "note_id": "…",
  "title": "帖子标题",
  "desc": "帖子正文",
  "tags": ["美食"],
  "images": ["data/images/<note_id>/01.jpg"],
  "note_like_count": 1234,
  "top_comments": [
    {"content": "…", "like_count": 88, "create_time": 1700000000000, "ip_location": "广东"}
  ]
}
```

`--mode pairs`(默认)仍是 (评论, 回复) 配对导出,两种模式互不影响。

**运行规律(实测)**:评论接口有累积压力限流——连续采约 10–12 篇后,评论请求会静默拿不到数据(详情/图片不受影响),此时零捕获的笔记会被标为 `error` 待重试。冷却 15 分钟左右重新运行 `crawl` 即可自动补采(error 状态自动进队列);每次运行还会从推荐流发现 `feed_limit` 篇新帖。页面图片与详情走页面渲染路径,不受该限流影响。

## 使用

```powershell
# Windows
# 1. 校验 Cookie 与签名链路(建议首次必跑)
.venv\Scripts\python -m xhs_corpus validate

# 2. 抓取评论入库;可反复运行,自动断点续爬
.venv\Scripts\python -m xhs_corpus crawl

# 3. 导出 帖子+图片+高赞评论 JSONL(格式见下文"帖子详情、图片与高赞评论")
.venv\Scripts\python -m xhs_corpus export
```

```sh
# macOS / Linux
.venv/bin/python -m xhs_corpus validate
.venv/bin/python -m xhs_corpus crawl
.venv/bin/python -m xhs_corpus export
```

采集执行 [评论采集规则](comment_rules.md)：正文含 `@`/`＠` 或无法确认直接回复根评论的内容不采集。如需 (input, output) 配对等自定义结构,SQLite `comments` 表存有原始 JSON,可自行处理。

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
xhs_corpus/        # 源码:config 链接解析 parser 存储 签名传输 客户端 调度 详情/图片 导出 CLI
data/notes.txt     # 你的笔记链接列表(可选)
data/cookie.txt    # 你的 Cookie(自行创建)
data/xhs.db        # SQLite 原始数据(生成)
data/images/       # 帖子图片(生成,download_images = true 时)
data/corpus.jsonl  # 语料输出(生成)
tests/             # 离线单测
```

## 从已登录 Chrome 捕获 50 组训练样本

独立浏览器加载或签名校验失败时，可用 Computer Use 在已登录 Chrome 的推荐页打开帖子，在 DevTools → Network 中筛选 `/comment/`，展开回复并导出 **Export HAR (sanitized)**。按批导入，每批后检查有效数量，达到 50 后停止展开和记录：

```sh
.venv/bin/python run_training.py --har data/training_run/comments-03.har data/training_run/comments-04.har --limit 50
```

导入脚本复用原解析、SQLite 和导出逻辑，支持 HAR 的 base64 响应及重复导入；不足目标时退出码为 2，达到目标为 0。每条回复写入后计算过滤、去重后的数量，达到上限立即停止入库。纯内置表情编码（如 `[笑哭R]`）也会过滤。数据库可保留纯表情、过短或重复文本，但不入库含 @ 或回复关系不合格的评论；`training_data.jsonl` 只含有效配对；统计见同目录 `training_data.summary.json`。HAR 不要提交到公开仓库。
