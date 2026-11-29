"""支持的大模型厂商，以及根据 API Key 的格式识别厂商。

都走各家官方的 OpenAI 兼容接口（chat/completions + models）。
识别只看 Key 的格式，不会把 Key 发给别家去"试"；验证时只发给用户确认的那一家。
"""
import re

import httpx

# overseas=True 的走系统代理，国内的直连
PROVIDERS = {
    "zhipu": {
        "name": "智谱 GLM", "vendor": "智谱 AI", "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "overseas": False, "max_tokens": 131072, "prefer": [r"^glm-5\.\d", r"^glm-5", r"^glm-4\.\d"],
        "extra": {"thinking": {"type": "enabled"}}, "effort": True, "usage_opt": False,
        "console": "https://open.bigmodel.cn/usercenter/apikeys",
    },
    "deepseek": {
        "name": "DeepSeek", "vendor": "深度求索", "base_url": "https://api.deepseek.com",
        "overseas": False, "max_tokens": 32768, "prefer": [r"reasoner", r"^deepseek"],
        "console": "https://platform.deepseek.com/api_keys",
    },
    "dashscope": {
        "name": "通义千问", "vendor": "阿里云百炼", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "overseas": False, "max_tokens": 16384, "prefer": [r"^qwen3?-max", r"^qwen-plus", r"^qwen"],
        "console": "https://bailian.console.aliyun.com/?apiKey=1",
    },
    "moonshot": {
        "name": "Kimi", "vendor": "月之暗面", "base_url": "https://api.moonshot.cn/v1",
        "overseas": False, "max_tokens": 32768, "prefer": [r"^kimi-k\d", r"^kimi", r"^moonshot"],
        "console": "https://platform.moonshot.cn/console/api-keys",
    },
    "ark": {
        "name": "豆包", "vendor": "字节跳动 · 火山方舟", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "overseas": False, "max_tokens": 32768, "prefer": [r"doubao-seed", r"doubao.*pro", r"^doubao"],
        "console": "https://console.volcengine.com/ark/region:ark+cn-beijing/apiKey",
    },
    "qianfan": {
        "name": "文心", "vendor": "百度千帆", "base_url": "https://qianfan.baidubce.com/v2",
        "overseas": False, "max_tokens": 16384, "prefer": [r"^ernie-x?\d", r"^ernie"],
        "console": "https://console.bce.baidu.com/iam/#/iam/apikey/list",
    },
    "minimax": {
        "name": "MiniMax", "vendor": "MiniMax 稀宇科技", "base_url": "https://api.minimaxi.com/v1",
        "overseas": False, "max_tokens": 32768, "prefer": [r"^minimax-m\d", r"^minimax"],
        "console": "https://platform.minimaxi.com/user-center/basic-information/interface-key",
    },
    "siliconflow": {
        "name": "硅基流动", "vendor": "SiliconFlow（多家开源模型）", "base_url": "https://api.siliconflow.cn/v1",
        "overseas": False, "max_tokens": 16384, "prefer": [r"deepseek-ai/DeepSeek-R", r"deepseek-ai/DeepSeek", r"Qwen/Qwen3"],
        "console": "https://cloud.siliconflow.cn/account/ak",
    },
    "openai": {
        "name": "OpenAI", "vendor": "OpenAI", "base_url": "https://api.openai.com/v1",
        "overseas": True, "max_tokens": 32768, "prefer": [r"^gpt-5(\.\d)?$", r"^gpt-5", r"^gpt-4\.1$", r"^gpt-4o$"],
        "max_tokens_field": "max_completion_tokens", "console": "https://platform.openai.com/api-keys",
    },
    "gemini": {
        "name": "Gemini", "vendor": "Google", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "overseas": True, "max_tokens": 32768, "prefer": [r"gemini-[\d.]+-pro$", r"gemini-[\d.]+-pro", r"gemini-[\d.]+-flash$"],
        "console": "https://aistudio.google.com/apikey",
    },
    "openrouter": {
        "name": "OpenRouter", "vendor": "OpenRouter（多家模型聚合）", "base_url": "https://openrouter.ai/api/v1",
        "overseas": True, "max_tokens": 32768, "prefer": [r"^deepseek/", r"^z-ai/glm", r"^qwen/"],
        "console": "https://openrouter.ai/keys",
    },
}
UNSUPPORTED = {
    "anthropic": "Anthropic Claude 的 Key（暂时还没接入，可以让我加上）",
}
SK_FAMILY = ["deepseek", "dashscope", "moonshot", "siliconflow", "openai"]


def public_list() -> list[dict]:
    return [{"id": k, "name": v["name"], "vendor": v["vendor"], "console": v["console"]} for k, v in PROVIDERS.items()]


def detect(key: str) -> dict:
    """按 Key 的格式猜厂商。certain=True 表示格式是这家独有的；否则给出候选，第一个是最可能的。"""
    k = key.strip()
    if not k:
        return {"candidates": [], "certain": False}

    def one(pid):
        return {"candidates": [pid], "certain": True}

    if k.startswith("sk-ant-"):
        return {"candidates": [], "certain": True, "unsupported": UNSUPPORTED["anthropic"]}
    if k.startswith("sk-or-"):
        return one("openrouter")
    if re.match(r"^sk-(proj|svcacct|admin)-", k) or "T3BlbkFJ" in k:
        return one("openai")
    if re.fullmatch(r"AIza[0-9A-Za-z_\-]{30,}", k):
        return one("gemini")
    if re.fullmatch(r"[0-9a-f]{32}\.[0-9A-Za-z]{10,}", k):
        return one("zhipu")
    if k.startswith("bce-v3/"):
        return one("qianfan")
    if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", k):
        return {"candidates": ["ark"], "certain": False}
    if k.startswith("eyJ") or k.startswith("sk-api-") or k.startswith("sk-cp-"):
        return {"candidates": ["minimax"], "certain": False}
    if k.startswith("sk-"):
        body = k[3:]
        if re.fullmatch(r"[0-9a-f]{32}", body):
            order = ["deepseek", "dashscope"]
        elif re.fullmatch(r"[a-z]{40,}", body):
            order = ["siliconflow"]
        elif re.fullmatch(r"[A-Za-z0-9]{48}", body):
            order = ["moonshot", "siliconflow"]
        else:
            order = []
        return {"candidates": order + [p for p in SK_FAMILY if p not in order], "certain": False}
    return {"candidates": [], "certain": False}


def pick_default_model(pid: str, models: list[str]) -> str:
    for pat in PROVIDERS[pid]["prefer"]:
        hits = sorted((m for m in models if re.search(pat, m, re.I)), reverse=True)
        if hits:
            return hits[0]
    return models[0] if models else ""


def client(pid: str, **kw) -> httpx.Client:
    # 国外厂商走系统代理，国内的直连
    return httpx.Client(trust_env=PROVIDERS[pid]["overseas"], **kw)


def list_models(pid: str, key: str) -> list[str]:
    """用这个 Key 去这家厂商拉模型列表，顺便验证 Key 是否有效。失败抛 ValueError（说人话）。"""
    p = PROVIDERS[pid]
    try:
        with client(pid, timeout=20) as c:
            r = c.get(f"{p['base_url']}/models", headers={"Authorization": f"Bearer {key.strip()}"})
    except httpx.HTTPError as e:
        raise ValueError(f"连不上{p['name']}的接口（{type(e).__name__}）" + ("，可能需要代理" if p["overseas"] else ""))
    if r.status_code in (401, 403):
        raise ValueError(f"{p['name']}说这个 Key 无效或没有权限")
    if r.status_code == 404:
        return []  # 这家不提供模型列表，Key 是否有效要等第一次调用才知道
    if r.status_code != 200:
        raise ValueError(f"{p['name']}接口返回了错误（{r.status_code}）：{r.text[:120]}")
    try:
        data = r.json().get("data", [])
    except ValueError:
        return []
    return sorted({m.get("id", "") for m in data if m.get("id")})
