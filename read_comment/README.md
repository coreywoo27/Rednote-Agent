# RedNote-Codex-v2（read_comment 模块）

小红书首页推荐 + 高赞一级评论采集器。结合两个项目的优点:

- **Spider_XHS 5.0.0**:纯 API 签名内核(`xhs_utils/`、`apis/xhs_pc_apis.py`),Node 子进程本地计算 b1 / x-s / x-t / x-s-common,`curl_cffi` 模拟 Chrome TLS 指纹——**无浏览器、速度快、资源占用低**
- **RedNote-Codex**:语料流水线思路——点赞门槛筛选、AI 质量筛选(有趣的评论)、训练对导出、SQLite 断点续爬、461 风控熔断与随机限速

## 功能

- 从首页推荐流(`homefeed_recommend`)翻页发现帖子,预筛**点赞 > 1000**
- 拉取帖子详情并复核门槛后入库(标题/正文/标签/图片/视频/作者/互动数)
- 分页拉取一级评论,仅保留**点赞 > 1000** 的评论
- **AI 质量筛选**:按 `prompt.md` 中的标准调用 LLM API,只保留**有趣的评论**
- 导出 LlamaFactory ShareGPT 格式训练数据,可直接用于 LlamaFactory 微调
- SQLite 断点续爬,中断后重跑自动继续;461 风控立即停机

## 环境要求

- Python 3.11+(内置 `tomllib`)
- Node.js 20+(签名算法通过 Node 子进程运行)
- 一个能登录小红书网页版的账号 Cookie
- 一个 OpenAI 兼容 API 的 Key(用于 AI 筛选)

## 安装

```powershell
cd F:\Rednote-Codex\read_comment
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```

## 配置

### Cookie + AI API Key

登录 www.xiaohongshu.com → F12 → Network → 任一请求 → 复制完整 Cookie 请求头,填入 `.env`:

```
COOKIES='a1=...; web_session=...; ...'
AI_API_KEY='sk-...'
```

AI_API_KEY 支持所有 OpenAI 兼容 API(DeepSeek / Qwen / GLM / OpenAI 等),默认使用 DeepSeek。

### 筛选标准(`prompt.md`)

编辑 `read_comment/prompt.md` 定义 AI 筛选规则,当前核心标准:**这条评论有趣吗?**
- 有梗(双关/反讽/自嘲/意外转折)
- 有共鸣(说出大家想说没说的话)
- 有个性(语气鲜活,不是套话)
- 有故事感(一句话有画面感)
- 机智回复(神评论/神补充)

## 使用

```powershell
# 1. 校验登录态(首次必跑)
.venv\Scripts\python main.py validate

# 2. 爬取:推荐流发现 + 详情 + 一级评论(默认登记 20 篇合格帖子)
.venv\Scripts\python main.py crawl

# 只处理库内待爬笔记(跳过推荐流发现)
.venv\Scripts\python main.py crawl --skip-discover

# 3. AI 筛选(按 prompt.md 标准判定帖子和评论质量)
.venv\Scripts\python main.py filter

# 重试上次 AI 筛选失败的笔记
.venv\Scripts\python main.py filter --retry

# 4. 导出训练对(可直接用于 LoRA 微调)
.venv\Scripts\python main.py export

# 不导出图片链接到语境中
.venv\Scripts\python main.py export --no-context
```

输出:`data/train_pairs.jsonl`

## 输出格式 (LlamaFactory ShareGPT)

```json
{"conversations": [{"from": "human", "value": "帖子标题\n帖子正文\n#标签\n[图片: url1, url2]"}, {"from": "gpt", "value": "一条有趣的评论 (赞:2300)"}]}
{"conversations": [{"from": "human", "value": "帖子标题\n帖子正文\n#标签\n[图片: url1, url2]"}, {"from": "gpt", "value": "另一条有趣的评论 (赞:1500)"}]}
```

同一语境(帖子内容+图片) + K 条不同的有趣回复(附赞数),让模型学习回复多样性和质量分布。

导出后直接可用:

```powershell
# 复制到 lora 训练目录
copy data\train_pairs.jsonl ..\lora\data\source\
```

## 项目结构

```
read_comment/
├── main.py                  # CLI:validate / crawl / filter / export
├── config.toml              # 阈值与限速配置
├── prompt.md                # AI 筛选标准(有趣的评论)
├── apis/xhs_pc_apis.py      # 复用自 Spider_XHS 的 PC API 层
├── xhs_utils/               # 复用自 Spider_XHS 的签名内核(Node JS)
├── v2/
│   ├── config.py            # 配置加载
│   ├── pipeline.py          # 发现 → 详情 → 评论调度
│   ├── filter.py            # AI 质量筛选调度
│   ├── store.py             # SQLite 断点存储 + AI 状态
│   └── export.py            # LoRA 训练对导出
└── data/                    # 运行生成(v2.db + train_pairs.jsonl)
```

## 注意事项

- `xsec_token` 有时效,过期会导致详情接口失败;重跑 `crawl` 会通过推荐流刷新 token 后续爬。
- 评论接口存在累积压力限流,连续采集多篇后可能暂时拿不到数据;冷却 10-15 分钟重跑即可补采。
- AI 筛选是独立步骤,可反复重跑;`ai_fail` 状态的笔记用 `--retry` 重试。
- 仅供个人学习研究,请控制频率,勿对外分发采集数据。



