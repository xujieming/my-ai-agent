"""Discover local Agent Skills and read instructions only on demand."""

from dataclasses import dataclass
import json
from pathlib import Path
import re


MAX_HEADER = 16_384
MAX_BODY = 65_536
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


@dataclass(frozen=True)
class Skill:
    description: str
    manifest: Path
    root: Path


def read_metadata(source):
    """Read the frontmatter, leaving the file positioned at the Markdown body."""
    if source.readline(MAX_HEADER).rstrip().decode("utf-8-sig") != "---":
        raise ValueError("SKILL.md 缺少元数据区。")
    values = {}
    field = None
    remaining = MAX_HEADER
    while True:
        raw = source.readline(remaining + 1)
        if not raw or len(raw) > remaining:
            raise ValueError("SKILL.md 的元数据未结束或过长。")
        remaining -= len(raw)
        if raw.rstrip() == b"---":
            break
        line = raw.decode("utf-8").rstrip()
        if line.startswith((" ", "\t")) and field:
            values[field].append(line.strip())
        elif line and not line.startswith(("#", " ", "\t")):
            key, delimiter, value = line.partition(":")
            field = key if delimiter and key in {"name", "description"} else None
            if field:
                values[field] = [value.strip()]
    return {key: metadata_text(lines) for key, lines in values.items()}


def metadata_text(lines):
    head, *tail = lines
    if head and head[0] in "|>" and set(head[1:]) <= set("+-123456789"):
        return " ".join(" ".join(tail).split())
    value = " ".join([head, *tail]).strip()
    if value.startswith('"'):
        value, _ = json.JSONDecoder().raw_decode(value)
    elif value.startswith("'"):
        match = re.match(r"'((?:[^']|'')*)'", value)
        if not match:
            raise ValueError("SKILL.md 的元数据引号未闭合。")
        value = match.group(1).replace("''", "'")
    else:
        value = re.split(r"\s+#", value, maxsplit=1)[0]
    return " ".join(value.split())


def scoped_manifest(manifest, root):
    target = manifest.resolve(strict=True)
    if not target.is_relative_to(root) or target.name != "SKILL.md" or not target.is_file():
        raise ValueError("SKILL.md 必须位于已发现的技能目录内。")
    return target


class SkillCatalog:
    def __init__(self, workspace, app_directory):
        self.skills = {}
        roots = set()
        for base, relative in (
            (workspace, ".agents/skills"),
            (workspace, "skills"),
            (app_directory, "skills"),
            (Path(__file__).resolve().parent, "skills"),
        ):
            try:
                base = base.resolve()
                root = (base / relative).resolve(strict=True)
                if root in roots or not root.is_relative_to(base) or not root.is_dir():
                    continue
                roots.add(root)
                manifests = sorted(root.glob("*/SKILL.md"))
            except (OSError, RuntimeError):
                continue
            for manifest in manifests:
                self.register(manifest, root)

    def register(self, manifest, root):
        name = manifest.parent.name
        if name in self.skills or len(name) > 64 or not SLUG.fullmatch(name):
            return
        try:
            with scoped_manifest(manifest, root).open("rb") as source:
                fields = read_metadata(source)
        except (OSError, RuntimeError, ValueError):
            return
        description = fields.get("description", "")
        if fields.get("name") == name and 1 <= len(description) <= 1024:
            self.skills[name] = Skill(description, manifest, root)

    def load(self, name):
        if not isinstance(name, str) or name not in self.skills:
            raise ValueError("请使用技能目录中列出的名称。")
        skill = self.skills[name]
        try:
            with scoped_manifest(skill.manifest, skill.root).open("rb") as source:
                if read_metadata(source).get("name") != name:
                    raise ValueError("技能名称已变更，请重新发送任务以刷新技能目录。")
                body = source.read(MAX_BODY + 1)
        except RuntimeError as error:
            raise ValueError("无法解析技能文件。") from error
        if len(body) > MAX_BODY:
            raise ValueError("SKILL.md 的正文超过 64 KiB。")
        content = body.decode("utf-8").strip()
        if not content:
            raise ValueError("SKILL.md 的正文为空。")
        return content
