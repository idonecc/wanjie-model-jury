# ⚖ 模型陪审团 · Model Jury

> 一个问题，让 **5 个不同厂商的大模型开一场庭审**：并行独立作答 → 匿名交叉质证打分 → 票选庭长终审。
> 用**模型多样性**对冲**单模型幻觉**，把「该信哪个」交给一场可视化的 AI 庭审。
>
> 🌐 在线体验：**https://aia.bj.cn/wanjie/** ｜ 📖 图文介绍：**https://aia.bj.cn/wenjie/jieshao.html**

基于 **[万界方舟](https://fangzhou.wanjiedata.com) MaaS** —— 一个 API Key 通吃 DeepSeek / 通义 / 智谱 / Kimi / MiniMax（OpenAI 兼容）。
《万界方舟 AI 实用技巧共创计划 · 第 1 期》参赛开源作品。

---

## 为什么需要它？

单个大模型经常「一本正经地胡说八道」，而你平时只开一个对话框，根本不知道它这次是不是在蒙你。

最经典的例子——**「9.11 和 9.9 哪个更大？」**：

| 模型 | 回答 |
|---|---|
| DeepSeek | ❌ 9.11 更大 |
| 通义 Qwen3-Max | ❌ 9.11 更大 |
| 智谱 GLM-4.6 | ✅ 9.9 更大 |
| 月之暗面 Kimi | ✅ 9.9 更大 |
| MiniMax 海螺 | ✅ 9.9 更大 |

**5 个里 2 个翻车。** 只问一个，你就可能被带沟里。

**一个人会被单个模型骗，但很难同时骗过一个交叉质证的陪审团。**

## 它怎么工作（三轮庭审）

1. **第一轮 · 独立陈述**：5 个不同厂商的模型并行独立作答（互相看不见）。
2. **第二轮 · 匿名交叉质证**：把答案去名、编号为「答案 A/B/C…」发给每个模型，让它们给同僚逐一打分(1–10)并点评。匿名，是为了防止「认亲偏袒」。
3. **第三轮 · 票选庭长终审**：同僚互评分最高的模型当「首席法官」，综合全部意见输出【终审结论】【共识点】【分歧点】【置信度】。

全程 SSE 流式直播，浏览器里像看一场真实庭审。

## 快速开始

### 方式一：Docker（推荐）

```bash
git clone https://github.com/idonecc/wanjie-model-jury.git
cd wanjie-model-jury
cp .env.example .env          # 填入你的万界方舟 API Key
docker compose up -d --build
# 打开 http://localhost:8099
```

### 方式二：本地 Python

```bash
pip install -r requirements.txt
cp .env.example .env          # 填入你的万界方舟 API Key
uvicorn server:app --host 0.0.0.0 --port 8099
```

### 获取 API Key

登录 [万界方舟控制台](https://fangzhou.wanjiedata.com) → 个人中心 → API Key → 创建。
`base_url` 为 `https://maas-openapi.wanjiedata.com/api`（OpenAI 兼容，任何 OpenAI SDK 直连）。

## 核心代码就这么简单

聚合平台把「多模型」从工程苦活变成一行配置——**换 `model` 字段，就换一位陪审员**：

```python
import requests
URL = "https://maas-openapi.wanjiedata.com/api/v1/chat/completions"
KEY = "你的万界方舟 API Key"   # 一个 Key，通吃全部模型

def ask(model, question):
    r = requests.post(URL,
        headers={"Authorization": f"Bearer {KEY}"},
        json={"model": model, "messages": [{"role": "user", "content": question}]})
    return r.json()["choices"][0]["message"]["content"]

for m in ["deepseek-v3.1", "qwen3-max", "glm-4.6", "kimi-k2.6", "minimax-m2.5"]:
    print(m, "→", ask(m, "9.11 和 9.9 哪个更大？"))
```

## 应用场景

- ✅ **数值/逻辑陷阱题**：自动揪出翻车的模型
- ✅ **有歧义的问题**：把不同模型的分歧点显式列出来
- ✅ **事实核查**：多模型互相印证，降低幻觉风险
- ✅ **重要决策前的二次确认**：与其信一个，不如开个庭
- ✅ **模型选型评测**：同一批问题跑一遍，看谁的同僚均分高

## 安全与生产化

- **自带 Key 通道**：公开部署时用户可填入自己的万界方舟 Key（仅存浏览器本地、经后端转发、不落库），保护部署方额度。
- **演示限流**：未填 Key 时走演示额度并全局限流，避免公网被刷。
- ⚠ **生产建议**：真正上线请增加**用户登录鉴权 + 每用户配额 + 审计日志**。本仓库给出的是可复现的最小实现，欢迎在此基础上加固。

## 技术栈

Python · FastAPI · httpx（异步并行调用）· SSE 流式 · 单文件零依赖前端 · Docker。约 250 行后端。

## 未来路线（欢迎 PR）

- [ ] 异构评审：给不同陪审员分配不同视角（事实 / 逻辑 / 反例）
- [ ] 证据检索轮：让模型给结论附可核查依据，进一步压幻觉
- [ ] 按问题类型动态选陪审员（数学题偏推理模型、写作题偏语言模型）
- [ ] 导出庭审报告（Markdown / PDF）
- [ ] 更多接入：把陪审团封装成一个 OpenAI 兼容 endpoint，供其他工具直接调用

## License

[MIT](./LICENSE) © 2026 idonecc — 自由使用、修改、商用，欢迎 Star 🌟
