"""Tool execution and model turns shared by the terminal and Web UI."""

import sys
from threading import Event, Lock

from workspace_tools import TOOLS


MAX_ROUNDS = 20


class Cancelled(Exception):
    pass


class Cancellation:
    def __init__(self):
        self.event = Event()
        self.lock = Lock()
        self.abort = None

    def check(self):
        if self.event.is_set():
            raise Cancelled()

    def cancel(self):
        self.event.set()
        with self.lock:
            if self.abort:
                self.abort()

    def set_abort(self, callback):
        with self.lock:
            self.abort = callback
            if callback and self.event.is_set():
                callback()


def run_tool(call, handlers, trace):
    name = call["name"]
    if trace:
        print(f"[工具] {name}", file=sys.stderr, flush=True)
    result = {"type": "tool_result", "tool_use_id": call["id"]}
    try:
        handler = handlers.get(name)
        if handler is None:
            raise ValueError(f"找不到工具 {name}。")
        result["content"] = handler(**call["input"])
    except (OSError, ValueError, TypeError) as error:
        result.update(content=str(error), is_error=True)
    return result


def agent_loop(messages, ask_model, handlers, trace=False, *, emit=None, cancel=None,
               prepare=None, checkpoint=None, tools=TOOLS):
    for _ in range(MAX_ROUNDS):
        if cancel:
            cancel.check()
        context = prepare(messages) if prepare else messages
        if emit:
            reply = ask_model(context, tools, emit=emit, cancel=cancel)
        else:
            reply = ask_model(context, tools)
        blocks = reply["content"]
        stop_reason = reply["stop_reason"]
        if stop_reason == "end_turn":
            messages.append({"role": "assistant", "content": blocks})
            if checkpoint:
                checkpoint()
            return "\n".join(block["text"] for block in blocks if block["type"] == "text")
        if stop_reason != "tool_use":
            raise RuntimeError(f"模型提前结束（{stop_reason}）。")

        calls = [block for block in blocks if block["type"] == "tool_use"]
        if not calls or any(not isinstance(call.get("id"), str) or not isinstance(call.get("name"), str)
                            or not isinstance(call.get("input"), dict) for call in calls):
            raise RuntimeError("模型返回的工具调用不完整。")
        messages.append({"role": "assistant", "content": blocks})
        results = []
        try:
            for call in calls:
                if cancel and cancel.event.is_set():
                    result = cancelled_result(call)
                else:
                    if emit:
                        emit("tool", name=call["name"])
                    try:
                        result = run_tool(call, handlers, trace)
                    except Cancelled:
                        result = cancelled_result(call)
                results.append(result)
        finally:
            for call in calls[len(results):]:
                results.append({"type": "tool_result", "tool_use_id": call["id"],
                                "content": "执行中断，未取得结果。", "is_error": True})
            messages.append({"role": "user", "content": results})
            if checkpoint:
                checkpoint()

    raise RuntimeError(f"已达到 {MAX_ROUNDS} 轮模型调用上限。")


def cancelled_result(call):
    return {
        "type": "tool_result", "tool_use_id": call["id"],
        "content": "用户已停止本次任务。", "is_error": True,
    }
