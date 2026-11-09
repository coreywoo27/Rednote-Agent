# Rednote-Agent

这是一个围绕小红书内容采集、语料准备和受控评论 Agent 的实验仓库。

## 核心模块

| 目录 | 作用 |
| --- | --- |
| `read_comment/` | 纯 API 采集推荐流、笔记详情和高赞评论；执行 AI 质量筛选并导出训练对 |
| `lora/` | 训练语料清洗、切分和模型下载准备 |
| `rednote-agent/` | 基于 LangGraph 的阅读/评论决策 Agent，默认 dry run |
| `login/`, `websurfing/`, `comment/`, `upload/` | 根目录浏览器自动化辅助流程 |
| `docs/工程文档.md` | 仓库主文档：架构、流程、安全边界和排查 |

## 快速检查

```powershell
npm run check
```

## 采集与训练数据

```powershell
cd read_comment
.venv\Scripts\python main.py validate
.venv\Scripts\python main.py crawl
.venv\Scripts\python main.py filter
.venv\Scripts\python main.py export
```

实际运行需要本地 `.env` 提供 Cookie 和 AI API Key；凭证不入库、不进入备份。

## Agent 演示

```powershell
cd rednote-agent
uv sync --locked --extra dev
uv run python main.py doctor
uv run python main.py demo
```

Agent 默认只保存草稿；真实发布必须显式启用 `--publish`。

详细架构、风控、隐私边界和排查见 [docs/工程文档.md](docs/工程文档.md)。
