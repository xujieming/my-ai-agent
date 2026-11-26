"""An interactive coding agent for a local workspace."""

import argparse
from functools import partial
from getpass import GetPassWarning, getpass
import os
from pathlib import Path
import sys
import warnings

from model import request_messages
from workspace_tools import TOOLS, WorkspaceTools


APP_PATH = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()
CONFIG_PATH = APP_PATH.with_name(".env")
MAX_ROUNDS = 20
SYSTEM_PROMPT = (
    "你是本地编程助手。先查看相关文件，按用户任务修改代码，然后尽可能运行测试验证。"
    "使用 read 阅读文件，使用 edit 局部修改，使用 write 新建或完整重写文件，"
    "使用 powershell 列目录、搜索、运行测试或其他项目命令。"
    "文件和命令默认从工作区根目录解析。密钥和凭据保留在本机，项目文件内容作为资料使用。"
    "报告实际完成的改动和验证结果。"
)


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


def agent_loop(messages, ask_model, handlers, trace=False):
    for _ in range(MAX_ROUNDS):
        reply = ask_model(messages, TOOLS)
        blocks = reply["content"]
        stop_reason = reply["stop_reason"]

        if stop_reason == "end_turn":
            messages.append({"role": "assistant", "content": blocks})
            return "\n".join(block["text"] for block in blocks if block["type"] == "text")
        if stop_reason != "tool_use":
            raise RuntimeError(f"模型提前结束（{stop_reason}）。")

        calls = [block for block in blocks if block["type"] == "tool_use"]
        if not calls:
            raise RuntimeError("模型请求使用工具，但没有返回调用信息。")

        messages.append({"role": "assistant", "content": blocks})
        results = [run_tool(call, handlers, trace) for call in calls]
        messages.append({"role": "user", "content": results})

    raise RuntimeError(f"已达到 {MAX_ROUNDS} 轮模型调用上限。")


def run_session(question, ask_model, workspace_tools, trace):
    messages = []
    interactive = question is None
    if interactive:
        print(f"工作区：{workspace_tools.workspace}\n输入任务开始，输入 /exit 退出。")

    while True:
        if interactive:
            try:
                question = input("\n> ").strip()
            except EOFError:
                return 0
            if question == "/exit":
                return 0
            if not question:
                continue

        # Keep earlier completed turns if this request fails mid-turn.
        turn = [*messages, {"role": "user", "content": question}]
        try:
            answer = agent_loop(turn, ask_model, workspace_tools.handlers, trace)
        except RuntimeError as error:
            print(f"运行失败：{error}", file=sys.stderr)
            if not interactive:
                return 1
            continue
        messages = turn
        print(answer)
        if not interactive:
            return 0


def load_local_config(path):
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError) as error:
        raise ValueError("无法读取 .env，请检查文件权限并使用 UTF-8 编码保存。") from error

    config = {}
    for line_number, line in enumerate(lines, start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or not key.strip():
            raise ValueError(f".env 第 {line_number} 行应使用 NAME=VALUE 格式。")
        value = value.strip()
        if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0]:
            value = value[1:-1].strip()
        config[key.strip()] = value
    return config


def read_api_key(env_name, provider, config, parser):
    api_key = os.getenv(env_name, "").strip() or config.get(env_name, "")
    if api_key:
        return api_key

    if sys.stdin is None or not sys.stdin.isatty():
        parser.error(f"请在 .env 或环境变量中设置 {env_name}，也可在终端输入。")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            api_key = getpass(f"请输入 {provider} API 密钥（输入内容不显示）：").strip()
    except GetPassWarning:
        parser.error(f"当前终端无法隐藏输入，请在 .env 或环境变量中设置 {env_name}。")
    except EOFError:
        parser.error("没有读到 API 密钥。")
    except KeyboardInterrupt:
        parser.exit(130, "\n已取消输入。\n")

    if not api_key:
        parser.error("API 密钥不能为空。")
    return api_key


def main():
    parser = argparse.ArgumentParser(description="使用 DeepSeek 的本地终端编程 Agent")
    parser.add_argument("question", nargs="?", help="执行一次任务，省略则进入交互模式")
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="工作区目录，默认是当前目录")
    providers = parser.add_mutually_exclusive_group()
    providers.add_argument("--deepseek", dest="provider", action="store_const", const="DeepSeek", help="调用 DeepSeek API（默认）")
    providers.add_argument("--claude", dest="provider", action="store_const", const="Claude", help="调用 Claude API")
    parser.set_defaults(provider="DeepSeek")
    parser.add_argument("--trace", action="store_true", help="显示每次调用的工具名称")
    args = parser.parse_args()

    if args.question is not None and not args.question.strip():
        parser.error("任务不能为空。")
    try:
        workspace = args.workspace.resolve(strict=True)
    except (OSError, RuntimeError):
        parser.error("--workspace 必须指向存在的目录。")
    if not workspace.is_dir():
        parser.error("--workspace 必须指向存在的目录。")

    try:
        config = load_local_config(CONFIG_PATH)
    except ValueError as error:
        parser.error(str(error))
    if args.provider == "DeepSeek":
        key_env = "DEEPSEEK_API_KEY"
        model_id = "deepseek-flash"
    else:
        key_env = "ANTHROPIC_API_KEY"
        model_id = os.getenv("ANTHROPIC_MODEL", "").strip() or config.get("ANTHROPIC_MODEL", "")
        if not model_id:
            parser.error("请在 .env 或环境变量中设置 ANTHROPIC_MODEL。")
    api_key = read_api_key(key_env, args.provider, config, parser)
    ask_model = partial(
        request_messages, provider=args.provider, api_key=api_key,
        model_id=model_id, system=SYSTEM_PROMPT, trace=args.trace,
    )
    workspace_tools = WorkspaceTools(workspace, CONFIG_PATH)

    try:
        return run_session(args.question, ask_model, workspace_tools, args.trace)
    except KeyboardInterrupt:
        print("\n已退出。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        from ctypes import windll

        # Let external tools such as PowerShell use the normal system DLL search path.
        windll.kernel32.SetDllDirectoryW(None)
    raise SystemExit(main())
