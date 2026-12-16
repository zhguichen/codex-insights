# 运行与报告

从 Skill 目录解析脚本绝对路径。使用本机 `uv run --script`，依赖由脚本头声明。首次需获取 Python 包和公开的 o200k_base 词表，报告离线可读。用独立的私有临时目录保存每次的索引和草稿，交付目录只放报告。不要用用户仓库作为临时目录。

## 采集和证据

下例的 `SKILL` 为本技能绝对路径，`WORK` 为该范围新建的私有目录，`OUT` 为新报告的绝对文件名。个人使用 `--personal`，项目整组替换为 `--project "/绝对项目目录"`。所有命令使用同一截止日和天数。日期参数可省，默认截止本地今天。

```sh
uv run --script "$SKILL/scripts/collect.py" --personal --days 30 --out "$WORK/stats.json"
uv run --script "$SKILL/scripts/collect.py" --personal --days 30 --sample 36
uv run --script "$SKILL/scripts/collect.py" --personal --days 30 --inspect "$CASE"
uv run --script "$SKILL/scripts/report.py" "$WORK/stats.json" "$WORK/review.json" "$OUT"
```

- `--end YYYY-MM-DD` 指最后一天，按实际日历换算用户要求的日期区间。按 `stats.json` 顶层的 `target` 读取指令原文。该索引含本机路径和轮次定位信息，不含原始消息，不向外分享。
- 工具读取 Codex 桌面端本地 `sessions`、`archived_sessions` 的 JSONL 与 Zstandard 文件。按用户主线程和轮次合并，按本地轮次的工作目录归属。仅统计具备 UserMessage 和 turn_context 的轮次。用量按每个 response_id 的 usage.total_tokens 加总，含缓存，不折算费用。模型按轮次上下文归类。工具计数为可识别的完成事件，显式引用不等于成功运行。无有效事件时，说明覆盖限制，仍可审查规则。
- `--sample N` 在工作目录之间轮流抽取最近轮次。根据数据规模调整 N，从样本中按时间、工作类型、项目和结果选出有代表性的案例。用 `--inspect ID1 ID2` 核实用户要求、助手最终答复及同一线程同一目录的前后轮。预览会截断，必要时按索引的 thread、turn 回读该轮用户消息与最终答复。勿复制原始对话、身份信息、密钥、工具输出和私人链接。报告只写脱敏概述及案例短码。
- 查找用户给出的报告或历史输出目录中同目标最近的报告。报告命名用 `insights-personal-日期.html` 或 `insights-project-项目名-日期.html`，同日重复生成加时间。传入 `--previous "/绝对路径/上期.html"` 比对目标指纹、原文和提案。逐项查上期报告的决定与采纳证据。局部采纳不能只看全文指纹。

## 编写 review.json

用真实内容替换以下示意数据。渲染器校验范围、案例、目标版本、行号覆盖和官网域名。按标题、列表、段落逐条判断，只有完整同义的条款才合并审查。原始记录中或文档内有敏感信息时，先在本地脱敏后单独撰写摘要，勿把敏感规则正文放入 HTML。

```json
{
  "target": "复制 stats.json 中的 target",
  "summary": "首要结论与决策",
  "activity": "两期差异、任务构成、抽样范围和数据限制",
  "habits": [
    {
      "kind": "优先尝试",
      "title": "用动作概括要调整的习惯",
      "observation": "适用场景、对话中的行为与结果，以及做法改变的理由",
      "example": "模仿用户语气写一句下次可直接使用的请求",
      "check": "下一次同类任务可观察的结果",
      "cases": ["案例短码"]
    }
  ],
  "findings": [
    {"title": "观察", "body": "场景、行为、结果和反例的脱敏概述", "cases": ["案例短码"]}
  ],
  "workflow": "可以复用的工作方式及是否值得做成技能或自动化",
  "deletion_review": "独立删除结论、可移除内容、删除代价与保留理由",
  "decisions": [
    {"action": "保留", "lines": [2, 2], "title": "规则意图", "reason": "独有作用", "cases": []},
    {"action": "删除", "lines": [3, 3], "title": "重复要求", "reason": "明确指出哪里覆盖了它", "cases": [], "new": "", "risk": "删除的影响", "test": "验证方式和实际结果"}
  ],
  "checked": "YYYY-MM-DD",
  "sources": [
    {"title": "官方页面名称", "url": "https://developers.openai.com/api/docs/guides/latest-model", "finding": "与你的实际使用相关的取舍"}
  ],
  "unverified": "",
  "followup": "上期采纳情况、新证据、未验证项或下次判定条件"
}
```

- habits 只写使用者自己可控制的行为，按优先顺序排列。kind 可用「优先尝试」「可以少做」「继续保持」，最优先的尝试至多一项，放在首位。只引用本范围真实案例。示例是脱敏改写，避免照抄用户原文。证据不足时填空数组并在 activity 说明样本局限。无需凑齐类别。助手遗漏和工具问题放在 findings，往期尝试写入 followup。
- 行号从 1 开始，首尾均包含。覆盖全部非空正文且无交叠。保留项不传 new。删除、迁出传空串。合并、改写填写含列表符号的完整替换行。所有改动填写 risk 和 test。迁出只列建议，不直接写入另一层。
- 新增用末行号加一作为起止行。填写 new、gap 和来自本范围的 cases。全局建议若只来自单个项目，必须有用户明确的长期个人要求并在 reason 写清依据，才可设 explicit_personal 为 true。无证据不新增。无案例时 findings 用空数组，按实际情况写明局限，不造案例。
- 检查报告里每项变更的原文、新文、规则数量和估算用量。区分文本缩减与行为改善。核对链接、导航和可展开条目。无须把报告传到外部服务。
