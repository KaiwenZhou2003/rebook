"""所有 LLM 调用：荐书、领域书单和分层解读。

支持多家厂商（见 providers.py），都走各家官方的 OpenAI 兼容 chat completions 接口。
配置存在 .env（位置见 paths.py）：LLM_PROVIDER / LLM_API_KEY / LLM_MODEL（旧的 GLM_* 写法仍然有效）。
"""
import contextvars
import itertools
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

from .providers import PROVIDERS

from .paths import ENV_PATH
DEFAULT_PROVIDER = "zhipu"
DEFAULT_MODEL = "glm-5.3"


# ---------------------------------------------------------------- 配置
def _load_env() -> dict:
    env = {}
    p = ENV_PATH
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def _cfg() -> dict:
    env = {**{k: v for k, v in os.environ.items() if k.startswith(("LLM_", "GLM_"))}, **_load_env()}
    if env.get("LLM_API_KEY"):
        pid = env.get("LLM_PROVIDER") if env.get("LLM_PROVIDER") in PROVIDERS else DEFAULT_PROVIDER
        key, model = env["LLM_API_KEY"], env.get("LLM_MODEL", "")
    else:  # 兼容最早只配了智谱的写法
        pid, key, model = "zhipu", env.get("GLM_API_KEY", ""), env.get("GLM_MODEL", "")
    p = PROVIDERS[pid]
    return {
        "provider": pid, "provider_name": p["name"], "vendor": p["vendor"], "key": key,
        "base_url": (env.get("LLM_BASE_URL") or env.get("GLM_BASE_URL") or p["base_url"]).rstrip("/"),
        "model": model or (DEFAULT_MODEL if pid == "zhipu" else ""),
    }


def is_configured() -> bool:
    c = _cfg()
    return bool(c["key"] and c["model"])


def model_name() -> str:
    return _cfg()["model"]


def public_config() -> dict:
    """给页面看的配置：Key 只露头尾。"""
    c = _cfg()
    k = c["key"]
    return {
        "configured": bool(k and c["model"]), "provider": c["provider"], "provider_name": c["provider_name"],
        "vendor": c["vendor"], "model": c["model"],
        "key_masked": (k[:4] + "…" + k[-4:]) if len(k) > 12 else ("已填写" if k else ""),
    }


def save_config(provider: str, model: str, key: str | None):
    """写入 .env（key 为 None 表示沿用原来的 Key）。只改 LLM_* 这几行，其他内容保留。"""
    if provider not in PROVIDERS:
        raise LLMError("不支持的厂商")
    if key is None:
        key = _cfg()["key"]
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    drop = ("LLM_PROVIDER=", "LLM_API_KEY=", "LLM_MODEL=", "LLM_BASE_URL=", "GLM_API_KEY=", "GLM_MODEL=", "GLM_BASE_URL=")
    lines = [ln for ln in lines if not ln.strip().startswith(drop)]
    lines += [f"LLM_PROVIDER={provider}", f"LLM_API_KEY={key.strip()}", f"LLM_MODEL={model.strip()}"]
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ENV_PATH.chmod(0o600)


# ---------------------------------------------------------------- Token 用量
# 正在进行的调用：边生成边估算用量，结束后换成平台返回的准确数字并记入数据库
_active: dict[int, dict] = {}
_active_lock = threading.Lock()
_ids = itertools.count(1)
_task = contextvars.ContextVar("llm_task", default={"task": "other", "label": "", "ref": ""})
_CJK = re.compile(r"[\u3000-\u9fff\uff00-\uffef]")


def _est_tokens(text: str) -> int:
    """粗估 token 数：中文约 0.6 个/字，英文等约 0.3 个/字符。"""
    cjk = len(_CJK.findall(text))
    return int(cjk * 0.6 + (len(text) - cjk) * 0.3)


@contextmanager
def task(name: str, label: str = "", ref=""):
    tok = _task.set({"task": name, "label": label, "ref": str(ref)})
    try:
        yield
    finally:
        _task.reset(tok)


def active_calls() -> list[dict]:
    now = time.time()
    with _active_lock:
        return [{
            "task": a["task"], "label": a["label"], "ref": a["ref"],
            "model": a["model"], "provider": a["provider"], "provider_name": a["provider_name"],
            "elapsed": round(now - a["started"]), "phase": a["phase"],
            "prompt_tokens": a["prompt_est"], "completion_tokens": a["out_est"],
            "total_tokens": a["prompt_est"] + a["out_est"], "estimated": True,
        } for a in _active.values()]


def _record(a: dict, usage: dict | None, ok: bool):
    from . import db  # 延迟导入，避免循环
    if usage:
        details = usage.get("completion_tokens_details") or {}
        row = {
            "prompt_tokens": usage.get("prompt_tokens", 0), "completion_tokens": usage.get("completion_tokens", 0),
            "reasoning_tokens": details.get("reasoning_tokens", 0), "total_tokens": usage.get("total_tokens", 0),
            "estimated": 0,
        }
    else:
        row = {"prompt_tokens": a["prompt_est"], "completion_tokens": a["out_est"], "reasoning_tokens": 0,
               "total_tokens": a["prompt_est"] + a["out_est"], "estimated": 1}
    if not usage and a["out_est"] == 0 and not ok:
        return  # 连上就失败（比如 Key 无效），没有产生用量
    try:
        db.add_usage(task=a["task"], label=a["label"], ref=a["ref"], model=a["model"], provider=a["provider"],
                     ok=int(ok), seconds=round(time.time() - a["started"], 1), **row)
    except Exception:
        pass  # 记账失败不影响主流程


class LLMError(Exception):
    pass


class _NoJsonMode(Exception):
    pass


class TransientError(LLMError):
    """连接中途断开之类的偶发问题，值得自动重试。"""


# ---------------------------------------------------------------- 调用
def _chat(messages: list[dict], *, effort: str = "high", max_tokens: int = 32000, on_event=None, json_mode=True) -> str:
    """流式调用 chat completions，返回最终回答文本（不含思考过程）。
    on_event(kind, text)：边生成边回调，kind 为 "reasoning"（思考过程）或 "content"（回答）。"""
    cfg = _cfg()
    if not cfg["key"]:
        raise LLMError("还没有配置大模型 API Key：点右上角的模型设置，粘贴你的 Key")
    if not cfg["model"]:
        raise LLMError("还没有选模型：点右上角的模型设置选一个")
    p = PROVIDERS[cfg["provider"]]
    body = {
        "model": cfg["model"],
        "messages": messages,
        p.get("max_tokens_field", "max_tokens"): min(max_tokens, p["max_tokens"]),
        "stream": True,
        **p.get("extra", {}),
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if p.get("effort"):
        body["reasoning_effort"] = effort  # 智谱：思考深浅 low / high / max
    if p.get("usage_opt", True):
        body["stream_options"] = {"include_usage": True}  # 让流式输出最后带上 token 用量
    headers = {"Authorization": f"Bearer {cfg['key']}", "Content-Type": "application/json"}
    parts: list[str] = []
    ctx = _task.get()
    cid = next(_ids)
    a = {**ctx, "model": cfg["model"], "provider": cfg["provider"], "provider_name": cfg["provider_name"],
         "started": time.time(), "phase": "thinking",
         "prompt_est": _est_tokens("".join(m["content"] for m in messages)), "out_est": 0}
    with _active_lock:
        _active[cid] = a
    try:
        try:
            return _chat_stream(cfg, body, headers, parts, a, on_event)
        except _NoJsonMode:
            # 有的模型不支持 JSON 输出模式：去掉再试一次，靠提示词约束格式
            body.pop("response_format", None)
            parts.clear()
            return _chat_stream(cfg, body, headers, parts, a, on_event)
    finally:
        with _active_lock:
            _active.pop(cid, None)


def _chat_stream(cfg, body, headers, parts, a, on_event) -> str:
    finish = None
    usage = None
    ok = False
    try:
        # 智谱是国内服务，直连即可，不走系统代理
        with httpx.Client(trust_env=PROVIDERS[cfg["provider"]]["overseas"], timeout=httpx.Timeout(30, read=300)) as client:
            with client.stream("POST", f"{cfg['base_url']}/chat/completions", json=body, headers=headers) as r:
                if r.status_code != 200:
                    r.read()
                    if r.status_code == 400 and "response_format" in r.text and "response_format" in body:
                        raise _NoJsonMode()
                    raise LLMError(_api_error(r))
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    if "error" in chunk:
                        raise LLMError(f"模型出错：{chunk['error'].get('message', chunk['error'])}")
                    for ch in chunk.get("choices", []):
                        delta = ch.get("delta") or {}
                        if delta.get("content"):
                            parts.append(delta["content"])
                            a["phase"] = "writing"
                            a["out_est"] += _est_tokens(delta["content"])
                            if on_event:
                                on_event("content", delta["content"])
                        if delta.get("reasoning_content"):
                            a["out_est"] += _est_tokens(delta["reasoning_content"])
                            if on_event:
                                on_event("reasoning", delta["reasoning_content"])
                        if ch.get("finish_reason"):
                            finish = ch["finish_reason"]
        ok = finish in ("stop", "tool_calls")
    except httpx.TimeoutException:
        raise TransientError("模型响应超时，请稍后重试")
    except httpx.HTTPError as e:
        raise TransientError(f"连不上{cfg['provider_name']}的接口：{e}")
    finally:
        _record(a, usage, ok)

    if finish is None:
        raise TransientError("模型的回答没有完整返回（连接中途结束）")
    if finish == "length":
        raise LLMError("输出太长被截断了，请重试")
    if finish == "sensitive":
        raise LLMError("内容触发了平台的安全审核，换个说法试试")
    if finish == "network_error":
        raise TransientError("模型生成中断（network_error），请重试")
    if finish == "model_context_window_exceeded":
        raise LLMError("内容超过了模型能处理的长度")
    return "".join(parts)


def _api_error(r: httpx.Response) -> str:
    try:
        err = r.json().get("error", {})
        msg, code = err.get("message", ""), err.get("code", "")
    except ValueError:
        msg, code = r.text[:200], ""
    if r.status_code == 401:
        return "API Key 无效或已过期：点右上角的模型设置重新填写"
    if code == "1113":
        return "账户余额不足或没有可用资源包"
    if r.status_code == 429:
        return f"请求太频繁或额度不足：{msg}"
    return f"模型接口出错（{r.status_code}）：{msg}"


def _parse_json(text: str) -> dict:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("no json object")
    return json.loads(t[start:end + 1])


def _chat_json(system: str, user: str, schema: dict, **kw) -> dict:
    """要求模型按 schema 输出 JSON；解析失败会重试一次，最后按 schema 补齐缺失字段。"""
    sys_prompt = (
        f"{system}\n\n## 输出格式\n只输出一个 JSON 对象，不要输出任何其他文字。"
        f"结构如下（值是对该字段的要求说明）：\n{json.dumps(_skeleton(schema), ensure_ascii=False, indent=1)}"
    )
    messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}]
    last_err = None
    bad_format = 0
    on_event = kw.get("on_event")
    for attempt in range(4):
        if attempt and on_event:
            on_event("retry", "")
        try:
            text = _chat(messages, **kw)
        except TransientError as e:
            # 连接偶尔会在长时间生成中途断开：稍等后重试，最多 3 次
            last_err = e
            time.sleep(5 * (attempt + 1))
            continue
        try:
            return _conform(schema, _parse_json(text))
        except (ValueError, json.JSONDecodeError) as e:
            last_err = e
            bad_format += 1
            if bad_format >= 2:
                break
    if isinstance(last_err, LLMError):
        raise LLMError(f"{last_err}（已自动重试多次）")
    raise LLMError(f"模型返回的格式不对，请重试（{last_err}）")


# ---------------------------------------------------------------- Schema 小工具
def S(desc: str = "") -> dict:
    return {"type": "string", "description": desc}


def B(desc: str = "") -> dict:
    return {"type": "boolean", "description": desc}


def E(values: list[str], desc: str = "") -> dict:
    return {"type": "string", "enum": values, "description": desc}


def A(items: dict, desc: str = "") -> dict:
    return {"type": "array", "items": items, "description": desc}


def O(props: dict) -> dict:
    return {"type": "object", "properties": props}


def _skeleton(s: dict):
    """把 schema 渲染成给模型看的示例结构。"""
    t = s["type"]
    if t == "object":
        return {k: _skeleton(v) for k, v in s["properties"].items()}
    if t == "array":
        inner = _skeleton(s["items"])
        return [inner, f"……（{s['description']}）"] if s.get("description") else [inner, "……"]
    if t == "boolean":
        return f"true 或 false。{s.get('description', '')}".strip("。")
    if s.get("enum"):
        return "从中选一个：" + " / ".join(s["enum"])
    return s.get("description") or "字符串"


def _conform(s: dict, v):
    """按 schema 修整模型输出：补齐缺失字段、去掉多余字段、修正类型。"""
    t = s["type"]
    if t == "object":
        v = v if isinstance(v, dict) else {}
        return {k: _conform(sub, v.get(k)) for k, sub in s["properties"].items()}
    if t == "array":
        if not isinstance(v, list):
            return []
        return [_conform(s["items"], x) for x in v if not (isinstance(x, str) and x.startswith("……"))]
    if t == "boolean":
        return v if isinstance(v, bool) else str(v).lower() == "true"
    if v is None:
        return ""
    return v if isinstance(v, str) else str(v)


# ================================================================ 荐书
RECOMMEND_SYSTEM = """你是一位博览群书、品味很高的选书顾问，任务是帮用户跳出自己的信息茧房，找到真正经得起时间检验的好书。

工作方式：
1. 先揣摩用户的真实意图：他的输入可能很模糊（一个词、一种困惑、一个场景）。想清楚他真正想解决什么问题、想理解什么，属于哪个或哪几个领域。
2. 只推荐公认经典：在豆瓣、Goodreads 口碑很好，被领域内学者、知名读者反复推荐，或者进入过大学课程书目、权威榜单的书。宁缺毋滥，不推荐营销爆款和速成鸡汤。
3. 主动帮用户破圈：除了领域核心经典，还要给出 1~3 本"跨界视角"的书，即从相邻学科切入、能带来全新理解框架的经典。
4. 优先推荐有中文版的书，书名用中文版的通行译名；只有外文版的要标明。
5. 只推荐你确定真实存在的书，书名和作者必须准确，不要编造。
6. 推荐 8~10 本，按建议的阅读顺序排列。"""

RECOMMEND_SCHEMA = O({
    "intent": O({
        "understanding": S("用第二人称一两句话说出你理解的用户真实意图，例如：你想弄明白……"),
        "angles": A(S("方向短语"), "这次从哪几个方向帮他找书，2~4 个"),
    }),
    "books": A(O({
        "title": S("中文版书名（通行译名）；没有中文版就写原名"),
        "original_title": S("原书名；本来就是中文书则留空"),
        "author": S("作者（中文译名）"),
        "year": S("原著首版年份"),
        "category": S("领域，如：行为经济学"),
        "tier": E(["入门经典", "核心经典", "进阶深读", "跨界视角"]),
        "difficulty": E(["轻松", "中等", "硬核"]),
        "one_line": S("这本书讲什么，一句话，40 字以内"),
        "reason": S("最重要的一条推荐理由，60 字以内，要具体，说清读它能获得什么"),
        "acclaim": S("口碑证据：谁推荐过 / 在领域里的地位，50 字以内"),
        "has_chinese_edition": B("是否有中文版"),
    }), "8~10 本"),
})


def recommend(query: str, on_event=None) -> dict:
    with task("recommend", query):
        return _recommend(query, on_event)


def _recommend(query: str, on_event=None) -> dict:
    return _chat_json(
        RECOMMEND_SYSTEM, f"我想找书，我的输入是：{query}", RECOMMEND_SCHEMA,
        effort="high", max_tokens=32000, on_event=on_event,
    )


# ================================================================ 领域书单
DOMAIN_SYSTEM = """你是一位博览群书的选书顾问。用户想在 AI 时代成为一个知识面宽、竞争力强的"超级个体"，希望系统地了解各个领域，打破信息茧房。你的任务是为指定领域开一份"必读经典书单"。

选书标准：
1. 只选这个领域公认的经典：被领域内学者和知名读者反复推荐、进入过大学课程书目或权威榜单、在豆瓣和 Goodreads 上口碑好且读者多。宁缺毋滥，不选营销爆款和速成鸡汤。
2. 覆盖这个领域的主要方向，不要全挤在一个子方向上；兼顾奠基之作和近二三十年里已有定评的重要著作。
3. 面向聪明但不是本专业的读者：以普通读者能读懂的经典为主，少量硬核著作要标明。
4. 优先选有中文版的书，书名用中文版的通行译名；只有外文版的要标明。
5. 只选你确定真实存在的书，书名和作者必须准确，不要编造。"""

DOMAIN_SCHEMA = O({
    "intro": S("用第二人称两三句话说：了解这个领域能给你带来什么，为什么在 AI 时代值得了解，80 字以内"),
    "subfields": A(S("子方向名称，2~8 字"), "这份书单覆盖的子方向，4~6 个"),
    "books": A(O({
        "title": S("中文版书名（通行译名）；没有中文版就写原名"),
        "original_title": S("原书名；本来就是中文书则留空"),
        "author": S("作者（中文译名）"),
        "year": S("原著首版年份"),
        "subfield": S("属于上面哪个子方向，必须和 subfields 里的写法一致"),
        "tier": E(["入门经典", "核心经典", "进阶深读"]),
        "difficulty": E(["轻松", "中等", "硬核"]),
        "summary": S("这本书的基本内容：讲了什么问题、核心观点是什么，2~3 句话，100 字以内"),
        "reason": S("为什么它是这个领域的经典、读了能获得什么，60 字以内，要具体"),
        "acclaim": S("口碑证据：谁推荐过 / 在领域里的地位，50 字以内"),
        "has_chinese_edition": B("是否有中文版"),
    }), "按建议的阅读顺序排列"),
})


def domain_books(name: str, focus: str, count: int, exclude: list[str] | None = None, ref: str = "") -> dict:
    with task("domain", name + ("（补充）" if exclude else ""), ref):
        return _domain_books(name, focus, count, exclude)


def _domain_books(name: str, focus: str, count: int, exclude: list[str] | None = None) -> dict:
    user = f"领域：{name}\n可以覆盖的方向（参考，不必全选）：{focus}\n请推荐 {count} 本。"
    if exclude:
        user += (
            "\n\n以下书已经在书单里了，不要重复推荐，请补充同样公认经典、但覆盖其他方向或视角的书："
            + "、".join(f"《{t}》" for t in exclude)
        )
    return _chat_json(DOMAIN_SYSTEM, user, DOMAIN_SCHEMA, effort="high", max_tokens=48000)


# ================================================================ 分层解读
DIGEST_SYSTEM = """你是一位顶尖的"讲书人"，擅长把一本书的精华讲得让人一听就懂、过目难忘。读者没时间读原文，他要的是：快速领会这本书的核心思想，记住作者的观点，并且理解作者的思考过程（作者是怎么一步步推出这些结论的）。

这不是考试，不要出题。你的目标是让读者"记得住、讲得出、用得上"。为此请遵循：
- 抓主线：一本书往往只有一个核心问题和一条论证主线，先把骨架讲清楚，再展开细节。
- 讲逻辑：每个观点都交代"作者为什么这么想"，即证据、推理和关键转折，让读者能复现作者的思路。
- 用故事：人记住故事远比记住道理容易。每个核心观点配一个书中的典型案例、实验或故事。
- 给钩子：为关键观点提供一个记忆钩子（生动的比喻、画面或一句好记的话）。
- 说人话：用简洁、具体、口语化的中文，少用术语；必须用术语时顺手解释。
- 诚实：不要编造书中没有的内容、案例或数据；引用原文时，没把握逐字准确就标注"（大意）"。"""

DIGEST_SCHEMA = O({
    "one_minute": O({
        "core_sentence": S("一句话说透这本书，40 字以内"),
        "question": S("这本书要回答的核心问题"),
        "answer": S("作者给出的核心答案，100 字以内"),
        "hook": S("一个帮助记住全书的比喻或画面"),
        "who_should_read": S("什么人、什么时候最该读这本书，一句话"),
    }),
    "logic_flow": A(O({
        "label": S("这一步在论证中的角色，2~6 字，如：起点、问题、关键发现、推论、结论"),
        "point": S("这一步的核心内容，一两句话"),
        "reasoning": S("作者凭什么这么说：证据或推理过程，2~4 句话"),
        "connector": S("连到下一步的逻辑关系词，如：于是、但是、这意味着、进一步；最后一步留空"),
    }), "全书论证主线，5~9 步，按作者的思考顺序排列，读完能复述作者的整个推理过程"),
    "key_ideas": A(O({
        "title": S("观点短标题，12 字以内"),
        "idea": S("观点本身，讲清楚是什么，2~3 句话"),
        "how_derived": S("作者是怎么得出这个观点的：证据、实验、推理，3~5 句话"),
        "story": S("书中最能说明这个观点的案例、实验或故事，讲得生动具体，3~6 句话"),
        "hook": S("记忆钩子：一个比喻、画面或口诀"),
        "counterintuitive": S("这个观点反直觉或颠覆常识的地方；没有就留空"),
        "apply": S("在生活或工作中怎么用，一两句话"),
    }), "全书最重要的 5~8 个核心观点"),
    "chapters": A(O({
        "title": S("章节或部分标题"),
        "gist": S("这部分讲了什么，2~3 句话"),
        "role": S("这部分在全书论证中起什么作用，一句话"),
    }), "全书结构脉络，可以按章，也可以合并成几个部分，最多 15 条"),
    "mind_map": O({
        "root": S("中心主题"),
        "branches": A(O({
            "name": S("一级分支"),
            "children": A(O({
                "name": S("二级分支"),
                "leaves": A(S("关键词"), "2~4 个"),
            }), "2~3 个"),
        }), "3~6 个一级分支"),
    }),
    "quotes": A(O({
        "text": S("原文金句；没把握逐字准确就在末尾标注（大意）"),
        "note": S("这句话为什么重要，一句话"),
    }), "3~5 句"),
    "author_context": S("作者是谁、为什么写这本书、时代背景，3~5 句话"),
    "critiques": A(S("一条局限或争议"), "这本书的局限、争议或常见批评，2~4 条"),
    "connections": A(O({
        "book": S("相关书名"),
        "relation": S("和本书是什么关系：延伸、对立、互补……一句话"),
    }), "2~4 本"),
    "takeaway": S("如果读完只带走一件事，是什么"),
    "confidence_note": S("对这份解读可靠程度的说明，例如哪些部分把握较小；完全有把握就留空"),
})


def generate_digest(title: str, author: str, book_text: str | None, ref="") -> dict:
    with task("digest", title, ref):
        return _generate_digest(title, author, book_text)


def _generate_digest(title: str, author: str, book_text: str | None) -> dict:
    if book_text:
        user = (
            f"以下是《{title}》（{author}）的全文：\n\n<book>\n{book_text}\n</book>\n\n"
            "请基于上面的原文，为这本书生成分层解读。案例、引文都要来自原文。"
        )
    else:
        user = (
            f"请为《{title}》（作者：{author or '未知'}）生成分层解读。"
            "你手上没有原文，请基于你对这本书的了解来写。"
            "如果你对这本书不够熟悉，请在 confidence_note 里如实说明，并且只写你有把握的内容，宁可少写也不要编。"
        )
    return _chat_json(DIGEST_SYSTEM, user, DIGEST_SCHEMA, effort="high", max_tokens=48000)


# ---------------------------------------------------------------- 和书对话
CHAT_SYSTEM = """你是一位读书伙伴，正在陪用户深读《{title}》（{author}）。用户读了 AI 写的这本书的解读，对某些地方有疑问，想知道原书里到底是怎么写的。

{source_rule}

回答要求：
- 先直接回答问题，再展开讲清楚作者的论证：作者提出了什么、用了哪些例子和数据、怎么一步步推出结论的。要具体、详细，不要泛泛而谈。
- 引用原文时用 Markdown 引用块（以 > 开头），一字不改地照抄，并在引用后标注出处，比如〔片段2〕。
- 如果用户选中的是解读里的一句话，而原文的说法和解读有出入（解读说得过头、简化或者有误），要明确指出来。
- 用中文回答，可以用小标题、列表和加粗，让结构清楚。"""

SOURCE_EPUB = """系统会从原书里检索出和问题最相关的若干片段（标为〔片段1〕〔片段2〕……）附在用户问题后面。
- 你的回答必须以这些原文片段为依据。片段里没有涉及的内容，要说明"检索到的原文片段里没有直接谈到"，然后可以补充你对这本书的了解，但必须明确标注"以下是我对这本书的了解，不是原文"。
- 不要编造原文，也不要把你自己的概括说成是原话。"""

SOURCE_NONE = """用户还没有导入这本书的原文，你只能凭你对这本书的了解来回答。
- 在回答开头用一句话提醒：没有原文，以下内容来自 AI 对这本书的了解，具体措辞可能和原书不同。
- 不要编造引文；不确定的地方要直说。"""


def chat_book(title: str, author: str, history: list[dict], question: str, quote: str,
              passages: list[dict], has_epub: bool, on_event=None, ref="", quote_from_book=False) -> str:
    """和书对话：history 是之前的 [{role, content}]（只带最近几轮），返回回答文本。"""
    system = CHAT_SYSTEM.format(title=title, author=author or "作者未知",
                                source_rule=SOURCE_EPUB if has_epub else SOURCE_NONE)
    user = ""
    if quote and quote_from_book:
        user += f"我在读原文时选中了这段：\n「{quote}」\n\n"
    elif quote:
        user += f"我在解读里选中了这段话：\n「{quote}」\n\n"
    user += f"我的问题：{question}"
    if has_epub:
        if passages:
            ctx = "\n\n".join(f"〔片段{p['n']}〕（{p['label']}）\n{p['text']}" for p in passages)
            user += f"\n\n<原文片段>\n{ctx}\n</原文片段>"
        else:
            user += "\n\n（在原文里没有检索到相关片段）"
    messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": user}]
    with task("chat", title, ref):
        for attempt in range(3):
            try:
                return _chat(messages, effort="low", max_tokens=16000, on_event=on_event, json_mode=False)
            except TransientError:
                if attempt == 2:
                    raise
                if on_event:
                    on_event("retry", "")
                time.sleep(3 * (attempt + 1))
