# Codex Insights

用 `$insights` 复盘 Codex 本地协作记录，找出反复返工的原因，逐条审查 `AGENTS.md`，生成可离线阅读的中文 HTML 报告。

## 使用

| 在 Codex 中输入 | 审查范围 |
| --- | --- |
| `$insights` | 最近 30 天的跨项目习惯和个人全局指令 |
| `$insights 只看我怎么用 Codex，给我一条最值得试的建议` | 根据真实对话直接给出建议和示例，跳过文件审查 |
| `$insights 当前项目` | 当前项目的协作记录和项目指令 |
| `$insights 复盘最近三个月` | 指定周期的个人复盘 |
| `$insights 检查上次优化效果` | 同一范围的往期报告、实际采纳情况和后续表现 |

个人和项目分别生成报告。项目目录下直接调用 `$insights` 仍然审查个人指令。指定项目后，上层规则只用于核对继承关系。

报告中的「给你的使用建议」会对照顺利完成和反复补充的任务，找出值得保持、可以少做或优先尝试的习惯。每项附一条贴合你语气的示例和下次判断效果的方法。Codex 漏掉已有要求、工具故障等问题单独记录，不要求你反复提醒。

每次复盘都会查阅 OpenAI 官方提示词和 Codex 指南。先检查能否删除过期或重复的约束，再考虑合并、改写、调整适用范围或新增。报告列出判断依据、预期风险、修改前后差异和验证情况。默认不修改指令文件。想采纳某项时，告诉 Codex 报告范围和建议编号即可。

## 安装

需要 Git、[uv](https://docs.astral.sh/uv/) 和能读取本地会话记录的 Codex 环境。使用有仓库访问权限的 GitHub 账号，配置好 SSH 后运行以下命令。

```sh
git clone git@github.com:zhguichen/codex-insights.git
cd codex-insights
dest="${CODEX_HOME:-$HOME/.codex}/skills/insights"
mkdir -p "$(dirname "$dest")" && mkdir "$dest" && cp -R skills/insights/. "$dest/"
```

目标目录存在时，安装命令会在复制前停止。打开新的 Codex 对话后输入 `$insights`。脚本使用 Python 3.11 及以上版本，uv 按脚本声明安装依赖。首次运行需要下载依赖和分词词表。

## 数据与隐私

- 采集脚本读取本机 Codex 桌面端的 `sessions` 和 `archived_sessions`，支持 JSONL 和 Zstandard 压缩记录。仅统计能识别出用户消息与轮次上下文的主会话。
- Token 用量按响应去重，含缓存输入。指令文本按 `o200k_base` 估算。两项均不能直接换算为费用。
- 复盘时，Codex 会查看抽样的对话片段。官网检索只使用公开的产品、模型和文档信息。
- 报告可能包含原始指令、项目约定和案例摘要。索引和草稿可能包含本机路径。请存放在仓库之外，分享前检查敏感内容。

完整工作流见 [SKILL.md](skills/insights/SKILL.md)。脚本用法和报告数据格式见 [运行说明](skills/insights/references/run.md)。
