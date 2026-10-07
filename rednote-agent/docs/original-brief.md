# RedNote-Codex-v2（agent构想和read_comment 模块）


### 训练数据，以便理解我们要做什么样的工作
train-data
https://huggingface.co/datasets/Veylann/RednoteComment/raw/main/train_pairs_new.jsonl

## agent构想
一个自动化脚本+模型的体系
框架：自己搭？/langchain 偏向后者
流程：1.登录（参考复用read-comment方法）--
     2.按规则发现帖子进入
     3.阅读帖子内容（爬虫可部分复用read-comment，只爬取帖子内容，然后要把
     4.从动作空间中选择（评论/退出）（评论/退出），如果退出就进下一步
       评论的具体过程由模型完成（模型来源是huggingface，大概是qwen2-vl-2b/qwen3-vl-4b这种）

     5.if state == exit：清除上一次浏览产生的kv-store（目的是不希望对以前帖子的记忆影响对下一个帖子的判断）
     6.按规则查找下一个帖子，进入，重复上面的过程
     7.达到预设浏览上限之后退出登录，关闭网页




### 你要做什么
1.评估agent构想可能性，完善修订方案
2.按照方案，在rednote-agent中搭建agent；项目结构应清晰有条理，便于分析；合理设置超参数，比如浏览数量上限，发现帖子的规则等。















## read-comment
/Users/woo/Documents/ChatGPT/小红书/read_comment

小红书首页推荐 + 高赞一级评论采集器。结合两个项目的优点:

- **Spider_XHS 5.0.0**:纯 API 签名内核(`xhs_utils/`、`apis/xhs_pc_apis.py`),Node 子进程本地计算 b1 / x-s / x-t / x-s-common,`curl_cffi` 模拟 Chrome TLS 指纹——**无浏览器、速度快、资源占用低**
- **RedNote-Codex**:语料流水线思路——点赞门槛筛选、AI 质量筛选(有趣的评论)、训练对导出、SQLite 断点续爬、461 风控熔断与随机限速

## 环境要求

- Python 3.11+(内置 `tomllib`)
- Node.js 20+(签名算法通过 Node 子进程运行)
- 一个能登录小红书网页版的账号 Cookie
- 一个 OpenAI 兼容 API 的 Key(用于 AI 筛选)



## 配置

### Cookie + AI API Key

登录 www.xiaohongshu.com → F12 → Network → 任一请求 → 复制完整 Cookie 请求头,填入 `.env`:

```
COOKIES='a1=...; web_session=...; ...'
AI_API_KEY='sk-...'
```

AI_API_KEY 支持所有 OpenAI 兼容 API(DeepSeek / Qwen / GLM / OpenAI 等),默认使用 DeepSeek。


```read-comment项目结构，可参考其登录部分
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

## 登录注意事项

- `xsec_token` 有时效,过期会导致详情接口失败;重跑 `crawl` 会通过推荐流刷新 token 后续爬。
- 评论接口存在累积压力限流,连续采集多篇后可能暂时拿不到数据;冷却 10-15 分钟重跑即可补采。   
- AI 筛选是独立步骤,可反复重跑;`ai_fail` 状态的笔记用 `--retry` 重试。
- 仅供个人学习研究,请控制频率,勿对外分发采集数据。



