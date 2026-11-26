"""Online Messages API adapter for the agent loop."""

import json
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


MESSAGES_ENDPOINTS = {
    "Claude": "https://api.anthropic.com/v1/messages",
    "DeepSeek": "https://api.deepseek.com/anthropic/v1/messages",
}
DEEPSEEK_OUTPUT_LIMITS = (8192, 16384, 32768)


def request_messages(messages, tools, *, provider, api_key, model_id, system, trace=False):
    payload = {
        "model": model_id,
        "system": system,
        "messages": messages,
        "tools": tools,
    }
    if provider == "DeepSeek":
        payload["thinking"] = {"type": "disabled"}

    limits = DEEPSEEK_OUTPUT_LIMITS if provider == "DeepSeek" else (4096,)
    for attempt, max_tokens in enumerate(limits):
        if attempt and trace:
            print(f"[模型] 输出被截断，调整到 {max_tokens:,} tokens 后重试。", file=sys.stderr, flush=True)
        payload["max_tokens"] = max_tokens
        reply = post_messages(payload, provider, api_key)
        if reply["stop_reason"] != "max_tokens":
            return reply

    raise RuntimeError(f"模型输出达到 {limits[-1]:,} tokens 后仍被截断。可以把任务拆成较小的步骤。")


def post_messages(payload, provider, api_key):
    request = Request(
        MESSAGES_ENDPOINTS[provider],
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "content-type": "application/json",
            "anthropic-version": "2023-06-01",
            "x-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            reply = json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"{provider} API 返回 HTTP {error.code}。") from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError(f"连接 {provider} API 失败（{error}）。") from error
    except json.JSONDecodeError as error:
        raise RuntimeError(f"{provider} API 返回了无效的 JSON。") from error

    if not isinstance(reply, dict) or "stop_reason" not in reply or not isinstance(reply.get("content"), list):
        raise RuntimeError(f"{provider} API 未返回有效的模型消息。")
    return reply
