"""File and PowerShell tools for the coding agent."""

import base64
from codecs import BOM_UTF8
from itertools import islice
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile, TemporaryFile
from time import monotonic

from skill_catalog import SkillCatalog


MAX_OUTPUT = 16_000
MAX_TIMEOUT = 300
LINE_ENDING = re.compile(r"\r\n|\n|\r")


def tool(tool_name, description, required, **properties):
    return {
        "name": tool_name,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


FILE_PATH = {"type": "string", "description": "Path to a UTF-8 text file in the workspace."}
TOOLS = [
    tool(
        "read", "Read a range of lines from a text file. Output includes line numbers.", ["path"],
        path=FILE_PATH,
        start_line={"type": "integer", "minimum": 1, "description": "First line, starting at 1."},
        max_lines={"type": "integer", "minimum": 1, "maximum": 400},
    ),
    tool(
        "write", "Create or overwrite a complete UTF-8 text file. Use edit for localized changes.",
        ["path", "content"], path=FILE_PATH,
        content={"type": "string", "description": "Full file contents."},
    ),
    tool(
        "edit", "Replace one unique occurrence of old_text with new_text in a text file.",
        ["path", "old_text", "new_text"], path=FILE_PATH,
        old_text={"type": "string", "minLength": 1, "description": "Exact old text without line numbers."},
        new_text={"type": "string", "description": "Replacement text. Can be empty to delete the match."},
    ),
    tool(
        "powershell", "Run a PowerShell command starting in the workspace. Returns output and exit code.",
        ["command"], command={"type": "string", "minLength": 1},
        timeout_seconds={"type": "integer", "minimum": 1, "maximum": MAX_TIMEOUT},
    ),
]


class WorkspaceTools:
    def __init__(self, workspace, config_path, cancel=None, *, review_shell=None):
        self.workspace = workspace
        self.app_directory = config_path.parent
        self.config_path = config_path.resolve()
        self.cancel = cancel
        self.review_shell = review_shell
        self.handlers = {
            "read": self.read,
            "write": self.write,
            "edit": self.edit,
            "powershell": self.powershell,
        }

    def toolset(self):
        catalog = SkillCatalog(self.workspace, self.app_directory)
        if not catalog.skills:
            return TOOLS, self.handlers
        entries = "\n".join(f"- {name}: {skill.description}" for name, skill in catalog.skills.items())
        load_skill = tool(
            "load_skill", "Read the Markdown instructions of a local skill by name. "
            "Use this when the user requests a skill or when its description matches the task.\n"
            "Available skill names and descriptions:\n" + entries, ["name"],
            name={"type": "string", "enum": list(catalog.skills)},
        )
        return [*TOOLS, load_skill], {**self.handlers, "load_skill": catalog.load}

    def file_path(self, path):
        if not isinstance(path, str) or not path.strip():
            raise ValueError("请提供工作区内的文件路径。")
        candidate = self.workspace / path
        if os.name == "nt" and any(":" in part for part in candidate.parts[1:]):
            raise ValueError("请提供普通文件路径。")
        try:
            target = candidate.resolve()
        except RuntimeError as error:
            raise ValueError("无法解析文件路径，请检查链接是否循环。") from error
        if not target.is_relative_to(self.workspace):
            raise ValueError("文件路径必须位于工作区内。")
        if target == self.config_path:
            raise ValueError("Agent 的密钥配置文件不可通过文件工具访问。")
        return target

    def read(self, path, start_line=1, max_lines=200):
        if type(start_line) is not int or start_line < 1:
            raise ValueError("start_line 必须是大于等于 1 的整数。")
        if type(max_lines) is not int or not 1 <= max_lines <= 400:
            raise ValueError("max_lines 必须在 1 到 400 之间。")

        result = []
        remaining = MAX_OUTPUT
        with self.file_path(path).open(encoding="utf-8-sig") as file:
            lines = islice(file, start_line - 1, start_line - 1 + max_lines + 1)
            for number, line in enumerate(lines, start=start_line):
                if number == start_line + max_lines:
                    result.append(f"［还有内容，可从第 {number} 行继续读取］")
                    break
                line = line.removesuffix("\n")
                numbered_line = f"{number}: {line}"
                if len(numbered_line) + 1 > remaining:
                    result.append(numbered_line[:remaining])
                    result.append("［输出已截断］")
                    break
                result.append(numbered_line)
                remaining -= len(numbered_line) + 1
        return "\n".join(result) or "［指定范围内没有内容］"

    def write(self, path, content):
        if not isinstance(content, str):
            raise ValueError("content 必须是文本。")
        target = self.file_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        replace_file(target, content.encode("utf-8"))
        return f"已写入 {target.relative_to(self.workspace)}"

    def edit(self, path, old_text, new_text):
        if not isinstance(old_text, str) or not old_text or not isinstance(new_text, str):
            raise ValueError("old_text 必须是非空文本，new_text 必须是文本。")
        target = self.file_path(path)
        original = target.read_bytes()
        encoding = "utf-8-sig" if original.startswith(BOM_UTF8) else "utf-8"
        source = original.decode(encoding)

        # The read tool normalizes newlines. Match literal text across either LF or CRLF.
        fragments = [re.escape(part) for part in LINE_ENDING.split(old_text)]
        pattern = re.compile(f"(?:{LINE_ENDING.pattern})".join(fragments))
        match = pattern.search(source)
        if match is None:
            raise ValueError("找不到 old_text，请先读取文件并复制原文。")
        if pattern.search(source, match.start() + 1) is not None:
            raise ValueError("old_text 匹配了多处，请补充上下文以定位唯一位置。")

        newline = LINE_ENDING.search(match.group()) or LINE_ENDING.search(source)
        replacement = LINE_ENDING.sub(newline.group() if newline else "\n", new_text)
        updated = source[:match.start()] + replacement + source[match.end():]
        replace_file(target, updated.encode(encoding), expected=original)
        return f"已修改 {target.relative_to(self.workspace)}"

    def powershell(self, command, timeout_seconds=60):
        if not isinstance(command, str) or not command.strip():
            raise ValueError("请提供 PowerShell 命令。")
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= MAX_TIMEOUT:
            raise ValueError(f"timeout_seconds 必须在 1 到 {MAX_TIMEOUT} 之间。")

        shell = shutil.which("pwsh") or shutil.which("powershell")
        if shell is None:
            raise ValueError("找不到 PowerShell，请检查 pwsh 或 powershell 是否在 PATH 上。")
        wrapper = (
            "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n"
            "$OutputEncoding = [Console]::OutputEncoding\n"
            "$ProgressPreference = 'SilentlyContinue'\n"
            "$global:LASTEXITCODE = 0\n"
            f"{command}\n"
            "if (-not $?) { if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; exit 1 }\n"
            "exit 0\n"
        )
        encoded = base64.b64encode(wrapper.encode("utf-16-le")).decode("ascii")
        if self.review_shell:
            self.review_shell(command, timeout_seconds)
        if self.cancel:
            self.cancel.check()
        # File-based capture keeps command output from growing the agent's memory.
        with TemporaryFile() as output:
            with subprocess.Popen(
                [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text", "-EncodedCommand", encoded],
                cwd=self.workspace, env={
                    key: value for key, value in os.environ.items()
                    if key.upper() not in {"DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"}
                },
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            ) as process:
                status = wait_for_shell(process, timeout_seconds, self.cancel)
            output.seek(0)
            captured = output.read(MAX_OUTPUT + 1)

        text = captured[:MAX_OUTPUT].decode("utf-8", errors="replace").rstrip("\r\n")
        if len(captured) > MAX_OUTPUT:
            text += "\n［输出已截断］"
        return f"{status}\n{text}" if text else status


def wait_for_shell(process, timeout_seconds, cancel):
    deadline = monotonic() + timeout_seconds
    try:
        while process.poll() is None:
            remaining = deadline - monotonic()
            if remaining <= 0:
                return f"执行超时（{timeout_seconds} 秒）"
            if cancel:
                cancel.check()
            try:
                process.wait(timeout=min(remaining, 0.15) if cancel else remaining)
            except subprocess.TimeoutExpired:
                continue
        return f"退出码：{process.returncode}"
    finally:
        if process.poll() is None:
            try:
                if os.name == "nt":
                    taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
                    subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"], timeout=4,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if process.poll() is None:
                process.kill()


def replace_file(target, content, expected=None):
    """Write before replacing so a failed write leaves the original file intact."""
    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
        if os.name != "nt" and target.exists():
            shutil.copymode(target, temporary)
        if expected is not None and target.read_bytes() != expected:
            raise ValueError("文件已被其他操作修改，请重新读取后再编辑。")
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
