"""Online Messages API adapter for the agent loop."""

import json
from queue import Empty, SimpleQueue
import socket
import sys
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


MESSAGES_ENDPOINTS = {
    "Claude": "https://api.anthropic.com/v1/messages",
    "DeepSeek": "https://api.deepseek.com/anthropic/v1/messages",
}
DEEPSEEK_OUTPUT_LIMITS = (8192, 16384, 32768)


def request_messages(messages, tools, *, provider, api_key, model_id, system, trace=False,
                     emit=None, cancel=None, max_tokens=None):
    payload = {
        "model": model_id,
        "system": system,
        "messages": messages,
        "tools": tools,
    }
    if provider == "DeepSeek":
        payload["thinking"] = {"type": "disabled"}
    if emit:
        payload["stream"] = True

    limits = DEEPSEEK_OUTPUT_LIMITS if provider == "DeepSeek" else (4096,)
    if max_tokens is not None:
        limits = (max_tokens,)
    for attempt, limit in enumerate(limits):
        if attempt and trace:
            print(f"[模型] 输出被截断，调整到 {limit:,} tokens 后重试。", file=sys.stderr, flush=True)
        if attempt and emit:
            emit("reset", detail=f"输出被截断，以 {limit:,} tokens 重试")
        payload["max_tokens"] = limit
        reply = post_messages(payload, provider, api_key, emit, cancel)
        if reply["stop_reason"] != "max_tokens":
            return reply

    raise RuntimeError(f"模型输出达到 {limits[-1]:,} tokens 后仍被截断。可以把任务拆成较小的步骤。")


def post_messages(payload, provider, api_key, emit, cancel):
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
        if emit:
            reply = collect_reply(stream_events(request, cancel), emit)
        else:
            with urlopen(request, timeout=30) as response:
                reply = json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"{provider} API 返回 HTTP {error.code}。") from error
    except (URLError, OSError) as error:
        raise RuntimeError(f"连接 {provider} API 失败（{error}）。") from error
    except json.JSONDecodeError as error:
        raise RuntimeError(f"{provider} API 返回了无效的 JSON。") from error

    if not isinstance(reply, dict) or "stop_reason" not in reply or not isinstance(reply.get("content"), list):
        raise RuntimeError(f"{provider} API 未返回有效的模型消息。")
    return reply


def stream_events(request, cancel):
    """Keep the caller interruptible even while waiting for HTTP response headers."""
    inbox = SimpleQueue()

    def receive():
        terminal = None
        try:
            with urlopen(request, timeout=30) as response:
                if cancel:
                    cancel.set_abort(lambda: interrupt_response(response))
                data = []
                for line in response:
                    if cancel:
                        cancel.check()
                    line = line.rstrip(b"\r\n")
                    if line.startswith(b"data:"):
                        data.append(line[5:].lstrip())
                    elif not line and data:
                        event = json.loads(b"\n".join(data))
                        data.clear()
                        if event.get("type") == "message_stop" or "error" in event:
                            terminal = event
                            break
                        inbox.put(event)
        except Exception as error:
            inbox.put(error)
        finally:
            if cancel:
                cancel.set_abort(None)
            if terminal is not None:
                inbox.put(terminal)
            inbox.put(None)

    Thread(target=receive, daemon=True).start()
    while True:
        if cancel:
            cancel.check()
        try:
            event = inbox.get(timeout=0.1)
        except Empty:
            continue
        if event is None:
            return
        if isinstance(event, Exception):
            raise event
        yield event


def interrupt_response(response):
    raw = getattr(getattr(response, "fp", None), "raw", None)
    connection = getattr(raw, "_sock", None)
    if connection:
        try:
            connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def collect_reply(events, emit):
    blocks, inputs = {}, {}
    stop_reason = None
    for event in events:
        kind = event.get("type")
        if "error" in event:
            raise RuntimeError("模型服务中断了输出，请重试。")
        if kind == "content_block_start":
            block = event["content_block"].copy()
            blocks[event["index"]] = block
            if block["type"] == "text" and block.get("text"):
                emit("text", value=block["text"])
        elif kind == "content_block_delta":
            index = event["index"]
            delta = event["delta"]
            if delta["type"] == "input_json_delta":
                inputs.setdefault(index, []).append(delta["partial_json"])
            elif delta["type"] in {"text_delta", "thinking_delta", "signature_delta"}:
                field = delta["type"].removesuffix("_delta")
                blocks[index][field] = blocks[index].get(field, "") + delta[field]
                if field == "text":
                    emit("text", value=delta[field])
        elif kind == "message_delta":
            stop_reason = event["delta"].get("stop_reason") or stop_reason
        elif kind == "message_stop" and stop_reason:
            if stop_reason != "max_tokens":
                for index, fragments in inputs.items():
                    raw = "".join(fragments)
                    if raw:
                        blocks[index]["input"] = json.loads(raw)
            return {"stop_reason": stop_reason, "content": [blocks[i] for i in sorted(blocks)]}
    raise RuntimeError("模型连接提前断开，本轮结果不完整。")
