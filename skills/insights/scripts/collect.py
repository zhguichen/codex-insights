# /// script
# requires-python = ">=3.11"
# dependencies = ["zstandard==0.26.0"]
# ///
"""Index local Codex desktop events without copying messages into the report data."""

import argparse
import hashlib
import io
import json
import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from functools import cache
from itertools import zip_longest
from pathlib import Path

import zstandard

HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).resolve()
TOOLS = {
    "CommandExecution": "终端",
    "ImageView": "查看图片",
    "FileChange": "编辑文件",
    "CollabAgentToolCall": "协作工具",
    "WebSearch": "网页检索",
}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def instruction(directory):
    override = directory / "AGENTS.override.md"
    if override.is_symlink():
        raise ValueError(f"覆盖文件为符号链接，请先核实归属 {override}")
    target = override if override.is_file() and override.read_text().strip() else directory / "AGENTS.md"
    if target.is_symlink():
        raise ValueError(f"规则文件指向外部或为符号链接，请先核实归属 {target}")
    return target


@cache
def repo(directory):
    for folder in (directory, *directory.parents):
        if (folder / ".git").exists():
            return folder
    return directory


def belongs(directory, project):
    if not directory.is_relative_to(project):
        return False
    nearest = repo(directory)
    return nearest == repo(project) or not (nearest / ".git").exists()


def logs():
    for directory in (HOME / "sessions", HOME / "archived_sessions"):
        for path in sorted(directory.rglob("*.jsonl*")):
            if path.name.endswith((".jsonl", ".jsonl.zst")):
                yield path


def entries(path):
    source = zstandard.open(path, "rb") if path.suffix == ".zst" else path.open("rb")
    with io.BufferedReader(source) as stream:
        for line_no, line in enumerate(stream, 1):
            # Ignore raw model responses, tool outputs and reasoning. Only index typed desktop events.
            if not any(
                mark in line[:200]
                for mark in (b"session_meta", b"turn_context", b"token_usage_record", b"item_completed")
            ):
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{path.name} 第 {line_no} 行无法解析") from error
            yield obj["type"], obj["payload"], obj["timestamp"]


def scan(start, end, project, details, exclude):
    seen = set()
    turns = {}
    missing = set()
    for path in logs():
        # A file can contain multiple days. Date filtering belongs on events.
        stream = entries(path)
        head = next(stream, None)
        if not head or head[0] != "session_meta":
            raise ValueError(f"缺少会话元数据 {path.name}")
        meta = head[1]
        thread = meta["id"]
        if meta.get("thread_source") != "user" or thread == exclude:
            stream.close()
            continue
        context = {}
        records = []
        for kind, a, timestamp in stream:
            if kind == "turn_context":
                context[a["turn_id"]] = (Path(a["cwd"]).resolve(), a["model"])
                continue
            if kind == "token_usage_record":
                item = {"type": "usage", "id": a["response_id"], "tokens": a["usage"]["total_tokens"]}
            elif kind == "event_msg" and a["type"] == "item_completed":
                item = a["item"]
                if item["type"] not in TOOLS and item["type"] not in {
                    "UserMessage",
                    "AgentMessage",
                    "McpToolCall",
                    "Extension",
                }:
                    continue
                keep = {"type", "id", "server", "kind", "phase"}
                if item["type"] == "UserMessage" or (details and item["type"] == "AgentMessage"):
                    keep.add("content")
                item = {k: v for k, v in item.items() if k in keep}
            else:
                continue
            time = datetime.fromisoformat(timestamp).astimezone()
            if start <= time.date() <= end:
                records.append((time, a["turn_id"], item))
        for time, turn, item in records:
            key = (thread, turn)
            if turn not in context:
                missing.add(key)
                continue
            directory, model = context[turn]
            if project and not belongs(directory, project):
                continue
            kind = item["type"]
            identity = (kind, item["id"])
            if identity in seen:
                continue
            seen.add(identity)
            if key not in turns:
                turns[key] = {
                    "thread": thread,
                    "turn": turn,
                    "directory": directory,
                    "prompts": [],
                    "answers": [],
                    "tools": Counter(),
                    "models": Counter(),
                    "tokens": 0,
                    "skills": Counter(),
                }
            row = turns[key]
            if kind == "usage":
                row["tokens"] += item["tokens"]
                row["models"][model] += 1
            elif kind == "UserMessage":
                content = " ".join(c["text"] for c in item["content"] if c["type"] == "text")
                row["prompts"].append((time, content))
                row["skills"].update(set(re.findall(r"\[\$([\w:-]+)\]\([^)]*/SKILL\.md\)", content)))
            elif kind == "AgentMessage":
                if details and item.get("phase") == "final_answer":
                    row["answers"].append(" ".join(c["text"] for c in item["content"] if c["type"] == "Text"))
            elif kind == "McpToolCall":
                row["tools"][item["server"]] += 1
            elif kind == "Extension":
                row["tools"][item["kind"]] += 1
            else:
                row["tools"][TOOLS[kind]] += 1
    rows = [r for r in turns.values() if r["prompts"]]
    counts = {"no_prompt": len(turns) - len(rows)}
    if not project:
        counts["unmapped"] = len(missing)
    for row in rows:
        row["time"] = min(t for t, _ in row["prompts"])
        row["case"] = digest(row["thread"] + "/" + row["turn"])[:10]
    return sorted(rows, key=lambda r: r["time"]), counts


def summarize(rows):
    days, hours, tools, models, skills, projects = (Counter() for _ in range(6))
    for row in rows:
        days[row["time"].date().isoformat()] += 1
        hours[row["time"].hour] += 1
        projects[str(row["directory"])] += 1
        for counts, key in ((tools, "tools"), (models, "models"), (skills, "skills")):
            counts.update(row[key])
    return {
        "threads": len({r["thread"] for r in rows}),
        "turns": len(rows),
        "messages": sum(len(r["prompts"]) for r in rows),
        "days": days,
        "hours": hours,
        "tokens": sum(r["tokens"] for r in rows),
        "metered": sum(bool(r["models"]) for r in rows),
        "tools": tools,
        "models": models,
        "skills": skills,
        "projects": projects,
    }


def clean(text):
    text = re.sub(r"<oai-mem-citation>.*", "", text, flags=re.DOTALL)
    text = re.sub(
        r"(?i)(?:密码|口令|密钥|账号|password|token[ =:]|api[_-]?key|admin\s)\s*[^\n]*", "[隐去]", text
    )
    text = re.sub(
        r"https?://\S+|[\w.+-]+@[\w.-]+|(?:sk-|ghp_|Bearer )\S+|[A-Za-z0-9_-]{35,}|\b1\d{10}\b",
        "[隐去]",
        text,
    )
    return " ".join(text.split())


def main():
    parser = argparse.ArgumentParser()
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--personal", action="store_true")
    scope.add_argument("--project", type=Path)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--end", type=date.fromisoformat, default=date.today())
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path)
    action.add_argument("--sample", type=int, help="按工作目录轮流抽取会话轮次，仅在终端预览")
    action.add_argument("--inspect", nargs="+", help="查看选定轮次和同一会话相邻轮次")
    args = parser.parse_args()
    if args.days < 1 or (args.sample is not None and args.sample < 1):
        parser.error("天数与样本量须大于零")
    project = args.project.resolve(strict=True) if args.project else None
    if project and (not project.is_dir() or project.is_relative_to(HOME) or HOME.is_relative_to(project)):
        parser.error("请选择具体项目目录，不可指向 Codex 个人目录或其上级")
    target = instruction(project or HOME)
    start = args.end - timedelta(days=args.days - 1)
    rows, gaps = scan(
        start - timedelta(days=args.days), args.end, project, args.inspect, os.environ.get("CODEX_THREAD_ID")
    )
    current = [r for r in rows if r["time"].date() >= start]
    previous = [r for r in rows if r["time"].date() < start]
    if args.out:
        if args.out.suffix != ".json":
            parser.error("索引只写入新 JSON 文件")
        text = target.read_text() if target.exists() else ""
        cases = {
            r["case"]: {
                "time": r["time"].isoformat(timespec="minutes"),
                "thread": r["thread"],
                "turn": r["turn"],
                "directory": str(r["directory"]),
            }
            for r in current
        }
        result = {
            "scope": "project" if project else "personal",
            "root": str(project or HOME),
            "target": str(target),
            "original": digest(text),
            "start": str(start),
            "end": str(args.end),
            "current": summarize(current),
            "previous": summarize(previous),
            "gaps": gaps,
            "cases": cases,
        }
        with args.out.open("x") as out:
            json.dump(result, out, ensure_ascii=False, indent=2)
        print(target, "本期", len(current), "上期", len(previous), "轮", dict(gaps))
        return
    if args.inspect:
        missing = set(args.inspect) - {r["case"] for r in current}
        if missing:
            parser.error("本范围没有这些轮次 " + ", ".join(sorted(missing)))
        selected = set()
        groups = defaultdict(list)
        for r in current:
            groups[(r["thread"], r["directory"])].append(r)
        for group in groups.values():
            for i, r in enumerate(group):
                if r["case"] in args.inspect:
                    selected.update(x["case"] for x in group[max(0, i - 1) : i + 2])
        sample = [r for r in current if r["case"] in selected]
    else:
        groups = defaultdict(list)
        for r in current:
            groups[r["directory"]].append(r)
        sample = [r for batch in zip_longest(*[reversed(g) for g in groups.values()]) for r in batch if r][
            : args.sample
        ]
    for r in sample:
        prompt = clean(" / ".join(p for _, p in r["prompts"]))
        print(
            r["case"],
            r["time"].strftime("%m-%d %H:%M"),
            r["directory"].name,
            prompt[: 700 if args.inspect else 110],
        )
        if args.inspect:
            for answer in r["answers"]:
                print("  ↳", clean(answer)[:550])


if __name__ == "__main__":
    os.umask(0o077)
    main()
