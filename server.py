"""
模型陪审团 · Model Jury —— 万界方舟 MaaS 一次调用多模型交叉评审
==============================================================
一个问题 → N 个不同厂商的大模型并行作答（陪审员陈述）
       → 每个模型匿名评审其他答案并打分（交叉质证）
       → 首席法官模型汇总共识、标出分歧、给出终审结论 + 置信度

只有"一个 Key 通吃多模型"的聚合平台（万界方舟）才玩得转的技巧：
用模型的多样性对冲单模型幻觉，把"信哪个"这件事交给一场可视化的 AI 庭审。

后端持有 API Key 做代理，前端永远拿不到密钥。全程 SSE 流式直播庭审。
"""
import os
import re
import time
import json
import asyncio
import pathlib
from collections import deque
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = pathlib.Path(__file__).parent


def _load_env():
    """极简 .env 读取，避免额外依赖。"""
    env_path = BASE_DIR / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


_load_env()

WANJIE_BASE_URL = os.environ.get("WANJIE_BASE_URL", "https://maas-openapi.wanjiedata.com/api").rstrip("/")
WANJIE_API_KEY = os.environ.get("WANJIE_API_KEY", "")

# 陪审团阵容：跨厂商，最大化"视角多样性"
JURORS = [
    {"id": "deepseek-v3.1", "name": "深索 · DeepSeek", "vendor": "深度求索", "emoji": "🔵"},
    {"id": "qwen3-max",     "name": "千问 · Qwen3-Max", "vendor": "阿里通义", "emoji": "🟣"},
    {"id": "glm-4.6",       "name": "智谱 · GLM-4.6",   "vendor": "智谱 AI",  "emoji": "🟢"},
    {"id": "kimi-k2.6",     "name": "月之暗面 · Kimi",  "vendor": "月之暗面", "emoji": "🟠"},
    {"id": "minimax-m2.5",  "name": "海螺 · MiniMax",   "vendor": "MiniMax",  "emoji": "🔴"},
]
CHIEF_JUDGE = "qwen3-max"  # 首席法官（终审汇总，需强综合能力）

# —— 公网演示保护 ——
# 这是公开链接，若都用服务端演示 Key 会被刷爆余额。策略：
# 1) 用户填自己的万界方舟 Key → 全程用用户的 Key（我们只做转发，不落库）
# 2) 未填 → 用服务端演示 Key，但全局限流（每小时上限），额度用完提示自带 Key
DEMO_MAX_PER_HOUR = 20
_demo_calls: deque = deque()  # 存放最近一次次演示庭审的发起时间戳


def demo_quota_ok() -> bool:
    now = time.monotonic()
    while _demo_calls and now - _demo_calls[0] > 3600:
        _demo_calls.popleft()
    return len(_demo_calls) < DEMO_MAX_PER_HOUR


THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def clean(text: str) -> str:
    """剥离推理模型的 <think> 段，只留最终结论。"""
    if not text:
        return ""
    text = THINK_RE.sub("", text)
    # 未闭合的 think（被 max_tokens 截断）也一并去掉开头段
    if "<think>" in text and "</think>" not in text:
        text = text.split("<think>")[-1]
    return text.strip()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # trust_env=False：忽略 shell 里的 HTTP(S)/SOCKS 代理，直连万界方舟公网
    app.state.client = httpx.AsyncClient(timeout=httpx.Timeout(120.0), trust_env=False)
    yield
    await app.state.client.aclose()


app = FastAPI(title="模型陪审团 · Model Jury", lifespan=lifespan)


async def call_model(client: httpx.AsyncClient, model: str, messages: list,
                     max_tokens: int = 900, temperature: float = 0.6,
                     api_key: str = "") -> dict:
    """调用万界方舟 chat/completions（OpenAI 兼容）。返回 {ok, content, usage, error}。"""
    url = f"{WANJIE_BASE_URL}/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key or WANJIE_API_KEY}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages,
               "max_tokens": max_tokens, "temperature": temperature}
    try:
        r = await client.post(url, headers=headers, json=payload)
        if r.status_code != 200:
            return {"ok": False, "content": "", "error": f"HTTP {r.status_code}: {r.text[:160]}"}
        data = r.json()
        content = clean(data["choices"][0]["message"]["content"])
        usage = data.get("usage", {})
        return {"ok": True, "content": content, "usage": usage, "error": None}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "content": "", "error": f"{type(e).__name__}: {e}"}


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def deliberate(question: str, api_key: str = ""):
    """三轮庭审，逐事件 SSE 推给前端。api_key 为空则用服务端演示 Key。"""
    client = app.state.client
    if not api_key and not WANJIE_API_KEY:
        yield sse("fatal", {"msg": "服务端未配置 WANJIE_API_KEY"})
        return

    yield sse("start", {"question": question, "jurors": JURORS, "chief": CHIEF_JUDGE})

    # ---------- 第一轮：陪审员独立陈述（并行） ----------
    yield sse("phase", {"round": 1, "title": "第一轮 · 陪审员独立陈述"})

    async def juror_statement(j):
        msgs = [
            {"role": "system", "content": "你是一位严谨、诚实的专家陪审员。若不确定请明说，不要编造。回答控制在 250 字内，直接给结论与关键依据。"},
            {"role": "user", "content": question},
        ]
        res = await call_model(client, j["id"], msgs, max_tokens=800, api_key=api_key)
        return j, res

    statements = {}
    tasks = [asyncio.create_task(juror_statement(j)) for j in JURORS]
    for fut in asyncio.as_completed(tasks):
        j, res = await fut
        statements[j["id"]] = res.get("content", "")
        yield sse("statement", {
            "juror": j["id"], "name": j["name"], "emoji": j["emoji"],
            "ok": res["ok"], "content": res.get("content", ""), "error": res.get("error"),
            "usage": res.get("usage", {}),
        })

    ok_ids = [j for j in JURORS if statements.get(j["id"])]
    if len(ok_ids) < 2:
        yield sse("fatal", {"msg": "有效陪审员不足 2 位，无法交叉评审"})
        return

    # ---------- 第二轮：交叉质证（匿名互评 + 打分） ----------
    yield sse("phase", {"round": 2, "title": "第二轮 · 交叉质证（匿名互评打分）"})

    # 给每份答案一个匿名编号，避免"认亲"偏袒
    labeled = list(enumerate([j for j in JURORS if statements.get(j["id"])]))
    anon = {j["id"]: f"答案{chr(65+i)}" for i, j in labeled}

    async def juror_review(reviewer):
        others = [j for i, j in labeled if j["id"] != reviewer["id"]]
        block = "\n\n".join(f"【{anon[j['id']]}】\n{statements[j['id']]}" for j in others)
        schema = ", ".join(f'"{anon[j["id"]]}": {{"score": 1-10, "comment": "一句话点评"}}' for j in others)
        msgs = [
            {"role": "system", "content": "你是交叉质证阶段的陪审员，只按事实与逻辑评审同僚答案，公正、简短。只输出 JSON，不要多余文字。"},
            {"role": "user", "content": (
                f"原始问题：{question}\n\n以下是其他陪审员对该问题的匿名答案，请逐一评审：\n\n{block}\n\n"
                f"请严格输出如下 JSON（分数越高越可信）：\n{{{schema}}}"
            )},
        ]
        res = await call_model(client, reviewer["id"], msgs, max_tokens=700, temperature=0.3, api_key=api_key)
        parsed = {}
        if res["ok"]:
            m = re.search(r"\{.*\}", res["content"], re.S)
            if m:
                try:
                    parsed = json.loads(m.group(0))
                except Exception:  # noqa: BLE001
                    parsed = {}
        return reviewer, parsed, res

    scores = {j["id"]: [] for i, j in labeled}   # target_id -> [score,...]
    id_by_anon = {v: k for k, v in anon.items()}
    rtasks = [asyncio.create_task(juror_review(j)) for i, j in labeled]
    for fut in asyncio.as_completed(rtasks):
        reviewer, parsed, res = await fut
        norm = []
        for anon_label, verdict in (parsed or {}).items():
            tgt = id_by_anon.get(anon_label)
            if not tgt or not isinstance(verdict, dict):
                continue
            try:
                sc = float(verdict.get("score"))
            except (TypeError, ValueError):
                continue
            scores[tgt].append(sc)
            norm.append({"target": tgt, "target_anon": anon_label,
                         "score": sc, "comment": str(verdict.get("comment", ""))[:120]})
        yield sse("review", {
            "reviewer": reviewer["id"], "name": reviewer["name"], "emoji": reviewer["emoji"],
            "ok": res["ok"], "verdicts": norm, "error": res.get("error"),
        })

    # 汇总同僚评分
    ranking = []
    for i, j in labeled:
        arr = scores.get(j["id"], [])
        avg = round(sum(arr) / len(arr), 2) if arr else None
        ranking.append({"juror": j["id"], "name": j["name"], "emoji": j["emoji"],
                        "anon": anon[j["id"]], "avg": avg, "votes": arr})
    ranking.sort(key=lambda x: (x["avg"] is not None, x["avg"] or 0), reverse=True)
    yield sse("ranking", {"ranking": ranking})

    # ---------- 第三轮：首席法官终审 ----------
    # 首席法官由陪审团票选：同僚均分最高者担任庭长，无有效评分则回退默认
    elected = next((r["juror"] for r in ranking if r["avg"] is not None), None)
    chief = elected or CHIEF_JUDGE
    chief_name = next((j["name"] for j in JURORS if j["id"] == chief), chief)
    yield sse("phase", {"round": 3, "title": f"第三轮 · 首席法官终审（票选庭长：{chief_name}）"})

    corpus = "\n\n".join(
        f"【{j['name']}（同僚均分 {next((r['avg'] for r in ranking if r['juror']==j['id']), 'NA')}）】\n{statements[j['id']]}"
        for i, j in labeled
    )
    judge_msgs = [
        {"role": "system", "content": "你是首席法官。综合全体陪审员的答案与互评分数，产出最终裁决。诚实标注不确定与分歧，不要偏袒任何单一模型。"},
        {"role": "user", "content": (
            f"原始问题：{question}\n\n各陪审员答案及同僚均分如下：\n\n{corpus}\n\n"
            "请输出：\n"
            "1. 【终审结论】最可信的答案（融合各方，纠正明显错误）\n"
            "2. 【共识点】各模型一致认同的部分\n"
            "3. 【分歧点】存在分歧或不确定之处（若无写\"无明显分歧\"）\n"
            "4. 【置信度】高/中/低，并给一句理由\n"
            "控制在 400 字内。"
        )},
    ]
    verdict = await call_model(client, chief, judge_msgs, max_tokens=1100, temperature=0.4, api_key=api_key)
    yield sse("verdict", {
        "chief": chief_name, "elected": bool(elected), "ok": verdict["ok"],
        "content": verdict.get("content", ""), "error": verdict.get("error"),
    })
    yield sse("done", {"msg": "庭审结束"})


@app.get("/api/health")
async def health():
    return {"ok": True, "demo_key": bool(WANJIE_API_KEY),
            "demo_quota_left": max(0, DEMO_MAX_PER_HOUR - len(_demo_calls)),
            "jurors": [j["id"] for j in JURORS]}


@app.get("/api/jury")
async def jury(request: Request, q: str, key: str = ""):
    q = (q or "").strip()
    if not q:
        return JSONResponse({"error": "empty question"}, status_code=400)

    # 用户自带 Key → 用用户的（只转发不落库）；否则用服务端演示 Key 并全局限流
    user_key = (key or "").strip()
    api_key = user_key
    if not api_key:
        if not demo_quota_ok():
            async def blocked():
                yield sse("fatal", {"msg": (
                    "公开演示额度本小时已用完（保护演示账户余额）。"
                    "请在上方「🔑 你的 API Key」填入你自己的万界方舟 Key 后再试——用你自己的 Key 不受限、也不消耗演示额度。"
                )})
            return StreamingResponse(blocked(), media_type="text/event-stream")
        _demo_calls.append(time.monotonic())

    async def gen():
        async for chunk in deliberate(q, api_key=api_key):
            if await request.is_disconnected():
                break
            yield chunk

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/", response_class=HTMLResponse)
async def index():
    return (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")


app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
