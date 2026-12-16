# /// script
# requires-python = ">=3.11"
# dependencies = ["zstandard==0.26.0", "tiktoken==0.14.0"]
# ///
"""Render a single-scope review. No entry point can apply rule changes."""

import argparse
import html
import json
import os
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import tiktoken
from collect import HOME, belongs, digest, instruction, repo

ACTIONS = ("删除", "合并", "改写", "迁出", "新增", "保留")
ASSETS = Path(__file__).resolve().parents[1] / "assets"


def esc(text):
    return html.escape(str(text))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_scope(data, review):
    root = Path(data["root"]).resolve(strict=True)
    personal = data["scope"] == "personal"
    require(
        personal
        and root == HOME
        or data["scope"] == "project"
        and not root.is_relative_to(HOME)
        and not HOME.is_relative_to(root),
        "范围不匹配",
    )
    target = instruction(root)
    require(str(target) == data["target"] == review["target"], "审查文件与采集范围不一致")
    if not personal:
        require(
            all(belongs(Path(c["directory"]).resolve(), root) for c in data["cases"].values()), "项目证据越界"
        )
    text = target.read_text() if target.exists() else ""
    require(data["original"] == digest(text), "规则文件有变动，请重新采集后审查")
    return target, text


def proposals(text, decisions, data):
    lines = text.splitlines()
    needed = {n for n, line in enumerate(lines, 1) if line.strip() and not line.lstrip().startswith("#")}
    covered = set()
    edits = []
    for d in decisions:
        action = d["action"]
        require(action in ACTIONS and d["reason"].strip(), "每项必须有动作和判断依据")
        start, end = d["lines"]
        if action == "新增":
            require(start == end == len(lines) + 1, "新增统一在文末，行号取总行数加一")
            require(d["cases"] and d["gap"].strip(), "新增须有证据并解释精简为何不足")
            if data["scope"] == "personal":
                roots = {repo(Path(data["cases"][c]["directory"])) for c in d["cases"]}
                require(d.get("explicit_personal") or len(roots) >= 2, "单一项目不足以新增全局规则")
            end -= 1
        else:
            span = set(range(start, end + 1))
            require(1 <= start <= end <= len(lines) and not covered & span, "行号越界或审查重复")
            covered.update(span)
        if action == "合并":
            require(start < end, "合并须覆盖多行")
        if action == "保留":
            require("new" not in d, "保留项不能替换原文")
            continue
        new = d["new"]
        if action in ("删除", "迁出"):
            require(new == "", "删除或迁出须清空")
        else:
            require(new.strip(), "缺少替换文字")
        require(d["test"].strip() and d["risk"].strip(), "须说明风险和验证情况")
        require(new.splitlines() != lines[start - 1 : end], "没有文本变化")
        edits.append((start - 1, end, new.splitlines()))
    require(needed <= covered, f"未审查行 {sorted(needed - covered)}")
    for a, b, new in sorted(edits, key=lambda edit: edit[0], reverse=True):
        lines[a:b] = new
    return "\n".join(lines) + ("\n" if lines and (not text or text.endswith("\n")) else "")


def refs(ids, data):
    parts = []
    for key in ids:
        require(key in data["cases"], f"案例不在本期审查范围内 {key}")
        c = data["cases"][key]
        stamp = c["time"][:16].replace("T", " ")
        parts.append(f"<time>{esc(stamp)} · {esc(key)}</time>")
    return "".join(parts)


def habit_advice(items, data):
    if not items:
        return "<p>本期缺少能支持具体建议的可比案例。</p>"
    cards = []
    for i, item in enumerate(items):
        kind = item["kind"]
        require(kind in ("优先尝试", "可以少做", "继续保持"), "使用建议类别无效")
        require(kind != "优先尝试" or i == 0, "只在首项列出最优先的尝试")
        require(item["cases"], "使用建议须有本期案例支撑")
        require(
            all(item[field].strip() for field in ("title", "observation", "example", "check")),
            "使用建议须包含具体行为、观察依据、请求示例和验证方法",
        )
        cards.append(
            f'<article><h3><span>{esc(kind)}</span>{esc(item["title"])}</h3>'
            f'<p>{esc(item["observation"])}</p><blockquote>{esc(item["example"])}</blockquote>'
            f'<p>{esc(item["check"])}</p>{refs(item["cases"], data)}</article>'
        )
    return "".join(cards)


def audit(data, review, text):
    decisions = review["decisions"]
    proposed = proposals(text, decisions, data)
    lines = text.splitlines()
    counts = Counter(d["action"] for d in decisions)
    cards = []
    prefix = "G" if data["scope"] == "personal" else "P"
    for index, d in enumerate(sorted(decisions, key=lambda d: ACTIONS.index(d["action"])), 1):
        a, b = d["lines"]
        action = d["action"]
        old = "\n".join(lines[a - 1 : b])
        diff = ""
        if action != "保留":
            if old:
                diff += f'<pre class="minus">{esc(old)}</pre>'
            if d["new"]:
                diff += f'<pre class="plus">{esc(d["new"])}</pre>'
            if action == "新增":
                diff += f"<p><b>缺口</b>　{esc(d['gap'])}</p>"
            diff += f"<p><b>风险</b>　{esc(d['risk'])}</p><p><b>验证</b>　{esc(d['test'])}</p>"
        else:
            diff = f"<pre>{esc(old)}</pre>"
        loc = f"L{a}" if a == b else f"L{a}–{b}"
        show = " open" if action != "保留" else ""
        cards.append(
            f"<details{show}><summary><em>{prefix}{index:02d}</em> {esc(action)}　{esc(d['title'])}"
            f"<small>{loc}</small></summary><p>{esc(d['reason'])}</p>{diff}{refs(d['cases'], data)}</details>"
        )
    enc = tiktoken.get_encoding("o200k_base")

    def size(s):
        return f"{len(s):,} 字符 · {len(enc.encode_ordinary(s)):,} tokens"

    totals = "　".join(f"{k} {counts[k]}" for k in ACTIONS)
    block = f'<p>{esc(review["deletion_review"])}</p><p class="totals">{totals}</p>'
    block += f'<p class="metric">{size(text)}　→　{size(proposed)}</p>'
    return block + "".join(cards), digest(proposed)


def bars(title, counts, limit=5):
    if not counts:
        return f"<div><h3>{title}</h3><small>无可统计记录</small></div>"
    top = Counter(counts).most_common(limit)
    entries = [
        f'<li><span>{esc(k)}</span><b>{v:,}</b><i style="width:{100 * v / top[0][1]:.2f}%"></i></li>'
        for k, v in top
    ]
    return f"<div><h3>{title}</h3><ul>{''.join(entries)}</ul></div>"


def usage(data):
    now, prev = data["current"], data["previous"]
    metrics = []
    for title, key in [
        ("会话", "threads"),
        ("交互轮次", "turns"),
        ("活跃天数", "days"),
        ("记录用量 · tokens", "tokens"),
    ]:
        value, old = (len(s[key]) if key == "days" else s[key] for s in (now, prev))
        metrics.append(f"<div>{title}<strong>{value:,}</strong><small>上期 {old:,}</small></div>")
    first, last = date.fromisoformat(data["start"]), date.fromisoformat(data["end"])
    peak = max(now["days"].values(), default=1)
    columns = []
    for index in range((last - first).days + 1):
        day = str(first + timedelta(days=index))
        count = now["days"].get(day, 0)
        columns.append(
            f'<div title="{day} · {count} 轮"><i style="height:{count / peak * 100:.2f}%"></i></div>'
        )
    histogram = f'<h3 class="trend">每日交互轮次</h3><div class="daily">{"".join(columns)}</div><div class="ends"><small>{first}</small><small>{last}</small></div>'
    groups = {f"{int(h):02}:00": n for h, n in now["hours"].items()}
    panels = [
        bars("活跃时段 · 轮", groups),
        bars("模型 · 响应", now["models"]),
        bars("工具 · 事件", now["tools"]),
        bars("显式引用技能 · 次", now["skills"]),
    ]
    if data["scope"] == "personal":
        ordered = sorted(now["projects"].values(), reverse=True)
        labels = {f"工作目录 {i + 1:02}": count for i, count in enumerate(ordered)}
        panels.insert(0, bars("工作目录 · 轮", labels))
    return (
        f'<div class="numbers">{"".join(metrics)}</div>{histogram}<div class="panels">{"".join(panels)}</div>'
    )


def official(review):
    items = []
    require(review["sources"] or review["unverified"], "缺少官网查阅记录")
    date.fromisoformat(review["checked"])
    for source in review["sources"]:
        link = urlparse(source["url"])
        require(
            link.scheme == "https"
            and link.hostname
            in {
                "developers.openai.com",
                "learn.chatgpt.com",
                "platform.openai.com",
                "openai.com",
                "help.openai.com",
            },
            "请引用官方原文",
        )
        items.append(
            f'<p><a rel="noreferrer" href="{esc(source["url"])}">{esc(source["title"])} ↗</a>　'
            f"{esc(source['finding'])}</p>"
        )
    if review["unverified"]:
        items.append(f"<p>未核实　{esc(review['unverified'])}</p>")
    return f"<small>{esc(review['checked'])}</small>" + "".join(items)


def render(data, review, prior):
    target, text = check_scope(data, review)
    personal = data["scope"] == "personal"
    title = "个人协作复盘" if personal else f"{target.parent.name} · 项目复盘"
    location = f"$CODEX_HOME/{target.name}" if personal else f"{target.parent.name}/{target.name}"
    require(review["deletion_review"].strip(), "缺少独立删除审查")
    changes, after = audit(data, review, text)
    state = {"target": digest(str(target)), "before": digest(text), "proposed": after, "end": data["end"]}
    marker = f'<meta name="insights" content="{esc(json.dumps(state))}">'
    last = "未引入往期报告"
    if prior:
        match = re.search(r'<meta name="insights" content="([^"]+)">', prior.read_text())
        require(match, "无法识别往期报告")
        prev = json.loads(html.unescape(match.group(1)))
        require(prev["target"] == state["target"] and prev["end"] <= data["end"], "往期范围或时间不匹配")
        status = (
            "与上期原文一致"
            if prev["before"] == state["before"]
            else "与上期提案全文一致"
            if prev["proposed"] == state["before"]
            else "与上期原文和提案均有差异"
        )
        last = f"{date.fromisoformat(prev['end'])} · {status}"
    readings = []
    for f in review["findings"]:
        require(f["cases"], "协作判断须引用本期案例")
        readings.append(
            f"<article><h3>{esc(f['title'])}</h3><p>{esc(f['body'])}</p>{refs(f['cases'], data)}</article>"
        )
    now = data["current"]
    notes = (
        f"本期用户消息 {now['messages']:,} 条，按本地日期和轮次工作目录归属。"
        f"用量覆盖 {now['metered']:,}/{now['turns']:,} 轮，含缓存输入，按响应去重。"
        "仅统计本地可读的用户主会话，排除本次对话、自动化和子任务。"
        f"两期有 {data['gaps']['no_prompt']} 轮缺少用户消息，未计入。"
        "技能按消息中明确关联的 SKILL.md 计数。文档用量按 o200k_base 估算。"
    )
    if personal:
        notes += f"两期共 {data['gaps']['unmapped']} 轮缺少工作目录上下文，未计入。"
    css = (ASSETS / "report.css").read_text()
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">{marker}
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{esc(title)} · {esc(data["end"])}</title><style>{css}</style></head>
<body><main><header><b>CODEX　/　INSIGHTS</b><span>{esc(data["start"])}　—　{esc(data["end"])}</span></header>
<h1>{esc(title)}</h1><p class="lead">{esc(review["summary"])}</p>
<nav><a href="#habits">给你的使用建议</a><a href="#usage">使用概览</a><a href="#behavior">协作观察</a><a href="#audit">规则审查</a><a href="#research">官方指南</a><a href="#track">效果追踪</a></nav>
<section id="habits"><h2>给你的使用建议</h2>{habit_advice(review["habits"], data)}</section>
<section id="usage">{usage(data)}<p>{esc(review["activity"])}</p></section>
<section id="behavior"><h2>协作观察</h2>{"".join(readings)}<p>{esc(review["workflow"])}</p></section>
<section id="audit"><h2>规则审查</h2><code>{esc(location)}</code>{changes}</section>
<section id="research"><h2>官方指南</h2>{official(review)}</section>
<section id="track"><h2>效果追踪</h2><small>{esc(last)}</small><p>{esc(review["followup"])}</p></section>
<footer>{esc(notes)}</footer></main></body></html>"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stats", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    require(args.output.suffix == ".html", "输出必须是新 HTML 文件")
    document = render(json.loads(args.stats.read_text()), json.loads(args.review.read_text()), args.previous)
    with args.output.open("x") as file:
        file.write(document)
    print(args.output.resolve())


if __name__ == "__main__":
    os.umask(0o077)
    main()
