# RedNote Agent

基于 LangGraph 的小红书阅读与评论 agent。可行性评估、方案修订和安全边界见
[docs/architecture.md](docs/architecture.md)，工程细节见
[docs/implementation.md](docs/implementation.md)。

流程：登录 → 按规则发现帖子 → 读取正文与图片 → 模型选择 `comment` / `exit`
→ 保存草稿或发布 → 清除本篇状态 → 下一篇 → 达到上限后结束会话。

默认只保存草稿。离线演示无需账号、模型权重或 API Key。

## 快速开始

需要 Python 3.11+；真实平台操作还需要 Node.js 20+ 和相邻的 `read_comment` 项目。
系统自带的 Python 3.9 不适用。本机已创建使用 Python 3.12 的 `.venv`。

```bash
# 新环境安装；本机已完成基础及开发依赖安装
uv venv --python 3.12
uv pip install -e '.[dev]'

# uv.lock 已记录依赖版本；需要复现时也可使用：
# uv sync --locked --extra dev

source .venv/bin/activate
python main.py doctor
python main.py demo
```

演示用 `data/demo.db`，合格样例 3 篇，预期 2 条草稿、1 次退出；广告和低赞样例被过滤。
再次使用同一数据库会跳过已处理帖子。需要重新演示时，指定新数据库：

```bash
python main.py demo --db data/demo-another.db
python main.py demo --max-notes 1 --max-comments 1 --db data/demo-one.db
```

`demo` 使用确定性的示例模型，只用于验证框架流程，不代表 Qwen 的实际生成效果。

## 连接真实平台与模型

```bash
cp .env.example .env
```

在 `.env` 中填写 `COOKIES` 和 `AI_API_KEY`。Cookie 从已登录网页的 Network
请求头获取；不会读取本机浏览器、复用相邻项目的 `.env` 或保存登录凭证。
当前提供的 `read_comment` 可用 Cookie 登录。其扫码/短信工厂引用的
`apis/xhs_pc_login_apis.py` 不在该项目中，因此当前无法使用扫码/短信登录。
适配器保留这些登录方式；原项目补齐该模块后即可启用，`doctor` 会报告能力。

```bash
python main.py validate                  # 只验证登录态
python main.py run --max-notes 3          # 调用模型，保存草稿

# 仅在 read_comment 补齐登录模块后可用：
# python main.py validate --login qrcode
# python main.py run --login phone --max-notes 3
```

模型二选一：

1. **兼容 API 服务（默认）**：设置 `model.backend="openai"`，
   `api_base` 指向运行 HF 模型的 vLLM / SGLang 等服务，`name` 与服务模型名一致。
   默认 `Qwen/Qwen3-VL-4B-Instruct`，地址 `http://localhost:8000/v1`；
   本地服务的 `AI_API_KEY` 可填 `local`。模型服务需自行启动，不会自动下载权重。
   此后端名称指协议，不限制模型提供方。
2. **本地 Hugging Face**：执行 `uv pip install -e '.[hf]'`，设置
   `model.backend="huggingface"`、模型仓库名或本地权重目录。
   支持 Qwen2-VL、Qwen2.5-VL、Qwen3-VL；默认按 CUDA → MPS → CPU 选择设备，
   可显式设置 `device`。首次推理按 HF 配置下载权重，CPU 会很慢。
   HF 推理依赖为可选项，本次未下载模型或验证本机完整推理。

配置 `model.max_images=0` 可只读取文字。视频目前只读取文字与封面，未实现视频帧采样。
图片链接可能过期；图片加载或模型输出无效时会记录失败，不会发布。

## 发布与导出

检查草稿：

```bash
python main.py export --out data/decisions.jsonl
```

真实发布必须显式指定 `--publish`：

```bash
python main.py run --publish --max-notes 3 --max-comments 1
```

此命令重新读取帖子、生成当前决策并发布，**不会自动发布历史草稿**。
离线 `demo` 永远不能发布。即使配置 `dry_run=false`，缺少 `--publish` 也会拒绝运行。
真实发布接口已实现并做模拟响应测试，本次没有使用真实账号进行端到端验证。

SQLite 按“账号 + 草稿/发布模式 + note_id”去重，因此草稿不阻止后续正式处理，
正式处理过的帖子不重复提交。运行开始就原子占用帖子，发送前持久化 `publishing`。
网络超时、未知响应或成功响应缺少 `comment_id` 会标记 `uncertain` 并停止。
程序中断遗留的 `claimed` / `publishing` 以及失败记录也不会自动重试，需人工核实。
不要通过换数据库绕过去重来重发结果不明的评论。

## 可调参数

所有配置见 [config.toml](config.toml)，未知键和非法区间会报错。
配置相对路径以配置文件所在目录为基准；CLI 的 `--db` / `--out` 以当前目录为基准。

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `session.max_notes` | 10 | 本轮新占用并尝试读取的帖子上限，失败也计入 |
| `session.max_comments` | 3 | 本轮草稿或成功发布上限；0 表示不处理帖子 |
| `session.max_errors` | 3 | 连续单篇失败达到此值后停止 |
| `discovery.source` | homefeed | 首页推荐，或 search 关键词搜索 |
| `discovery.max_pages` | 3 | 发现翻页上限，避免无限请求 |
| `discovery.min_likes` | 1000 | 点赞数大于或等于阈值，详情再次检查 |
| `discovery.note_types` | normal | 图文 normal / 视频 video |
| `include_keywords` | 空 | 正文/标题/标签至少命中一个；空表示不限 |
| `exclude_keywords` | 广告、抽奖 | 标题或详情命中任意一个则跳过 |
| `rate.interval_min/max` | 5–10 秒 | 发现和读取前的随机间隔 |
| `rate.comment_interval_min/max` | 30–60 秒 | 每次真实发布前的额外间隔 |
| `model.min_confidence` | 0.7 | 低于此值转为退出 |
| `model.max_comment_chars` | 200 | 超长输出转为退出 |
| `model.max_images` | 2 | 每篇送入模型的图片上限 |

关键词搜索设置 `source="search"`、`query="咖啡"`。
`discovery.page_size` 仅控制首页推荐；复用的搜索接口固定每页 20 条。
`platform.request_timeout` 控制发布请求；读取接口沿用 `read_comment` 的超时设置。

遇到 461 / 429 / 验证码 / 风控或登录失效，立即停止。
正常、失败和 Ctrl-C 都会关闭本次持有的 HTTP 会话与模型资源并记录运行状态。
框架采用纯 API，不会打开网页；结束会话不等同于服务端注销账号，也不会撤销原 Cookie。

## 项目结构

```text
rednote-agent/
├── main.py / pyproject.toml    CLI 与依赖
├── config.toml / .env.example 配置与凭证示例
├── src/rednote_agent/
│   ├── agent.py              LangGraph 单篇流程 + 有界会话调度
│   ├── platform.py           read_comment 适配与离线平台
│   ├── models.py             兼容 API / 本地 HF / 演示模型
│   ├── schema.py             帖子结构、决策与异常
│   ├── config.py / policy.py  参数校验、发现与输出规则
│   ├── interfaces.py         模型和平台的可替换协议
│   ├── store.py              SQLite 审计、占用与导出
│   ├── prompts/decision.md   决策提示词
│   └── fixtures/demo.json    离线样例
├── docs/                     方案与原始说明
└── tests/                    行为、失败恢复与 API 协议测试
```

## 验证

```bash
python -m pytest -q
ruff check src tests main.py
ruff format --check src tests main.py
```

退出码：0 成功；1 配置/普通失败或部分失败；2 风控/登录失效；3 发布结果不明确；130 中断。
`doctor` 只检查环境与导入，不验证凭证和模型服务的可用性。
原始数据仅用于理解任务，本次未执行模型训练。
本次具体结果与未实测部分见 [docs/validation.md](docs/validation.md)。
