# RedNote-Codex-v2（read_comment 模块）

小红书首页推荐 + 高赞一级评论采集器。结合两个项目的优点:

- **Spider_XHS 5.0.0**:纯 API 签名内核(`xhs_utils/`、`apis/xhs_pc_apis.py`),Node 子进程本地计算 b1 / x-s / x-t / x-s-common,`curl_cffi` 模拟 Chrome TLS 指纹——**无浏览器、速度快、资源占用低**
- **RedNote-Codex**:语料流水线思路——点赞门槛筛选、Top-K 评论导出、SQLite 断点续爬、461 风控熔断与随机限速

## 功能

- 从首页推荐流(`homefeed_recommend`)翻页发现帖子,预筛**点赞 > 1000**
- 拉取帖子详情并复核门槛后入库(标题/正文/标签/图片/视频/作者/互动数)
- 分页拉取一级评论,仅保留**点赞 > 1000** 的评论
- 导出 JSONL:每行一篇帖子,附**点赞最高的 5 条**一级评论
- SQLite 断点续爬,中断后重跑自动继续;461 风控立即停机

本目录现在作为 `F:\Rednote-Codex` 的 `read_comment` 模块运行。
原 `read_comment` 模块已备份到:

```
F:\Rednote-Codex\read_comment_backup_20260924
```

## 环境要求

- Python 3.11+(内置 `tomllib`)
- Node.js 20+(签名算法通过 Node 子进程运行)
- 一个能登录小红书网页版的账号 Cookie

## 安装

```powershell
cd F:\Rednote-Codex\read_comment
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```

## 配置 Cookie

登录 www.xiaohongshu.com → F12 → Network → 任一请求 → 复制完整 Cookie 请求头,填入:

```
F:\Rednote-Codex\read_comment\.env
```

格式如下:

```
COOKIES='a1=...; web_session=...; ...'
```

## 使用

```powershell
# 1. 校验登录态(首次必跑)
.venv\Scripts\python main.py validate

# 2. 爬取:推荐流发现 + 详情 + 一级评论(默认登记 20 篇合格帖子)
.venv\Scripts\python main.py crawl

# 只处理库内待爬笔记(跳过推荐流发现)
.venv\Scripts\python main.py crawl --skip-discover

# 3. 导出语料
.venv\Scripts\python main.py export
```

输出:`data/corpus.jsonl`

## 配置(`config.toml`)

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `min_note_likes` | 1000 | 帖子点赞门槛(严格大于) |
| `min_comment_likes` | 1000 | 评论点赞门槛(严格大于) |
| `top_k` | 5 | 每篇帖子导出的评论条数上限 |
| `feed_limit` | 20 | 每轮 crawl 登记的合格帖子数 |
| `max_comment_pages` | 100 | 单篇笔记评论最大页数 |
| `interval_min` / `interval_max` | 2 / 5 | 请求间隔随机区间(秒) |
| `db_path` | data/v2.db | SQLite 数据库路径 |
| `export_out` | data/corpus.jsonl | 导出文件路径 |

## 输出格式

```json
{
  "note_id": "...",
  "note_url": "https://www.xiaohongshu.com/explore/...",
  "title": "帖子标题",
  "desc": "帖子正文",
  "tags": ["美食"],
  "images": ["https://sns-webpic-qc.xhscdn.com/..."],
  "video": null,
  "liked_count": 12345,
  "nickname": "作者昵称",
  "top_comments": [
    {"content": "评论内容", "like_count": 5678, "nickname": "评论者", "ip_location": "广东"}
  ]
}
```

## 项目结构

```
read_comment/
├── main.py                  # CLI:validate / crawl / export
├── config.toml              # 阈值与限速配置
├── apis/xhs_pc_apis.py      # 复用自 Spider_XHS 的 PC API 层
├── xhs_utils/               # 复用自 Spider_XHS 的签名内核(Node JS)
├── v2/
│   ├── config.py            # 配置加载
│   ├── pipeline.py          # 发现 → 详情 → 评论调度
│   ├── store.py             # SQLite 断点存储
│   └── export.py            # JSONL 导出
└── data/                    # 运行生成(v2.db + corpus.jsonl)
```

## 注意事项

- `xsec_token` 有时效,过期会导致详情接口失败;重跑 `crawl` 会通过推荐流刷新 token 后续爬。
- 评论接口存在累积压力限流,连续采集多篇后可能暂时拿不到数据;冷却 10-15 分钟重跑即可补采。
- 仅供个人学习研究,请控制频率,勿对外分发采集数据。
