# 本地存档结构

笔枢不创建数据库，也不为书籍、章节或 Job 生成 UUID。用户为一本书选择一个固定的
Workflow Workspace（工作流工作区），全部 Workflow 直接在该目录中读写。

```text
my-novel/
├── archive/    # 伏笔、叙事债务等结构化长期索引
├── cache/      # Agent 输出与确定性脚本的中间文件
├── meta/       # 世界观、角色、故事规划、风格等可读资料
├── outline/    # 卷纲与近纲
├── story/      # 按章节号保存正文、状态和后验结果
└── world/      # 六个世界观维度的原始 JSON
```

## 使用方式

1. 为书籍确定一个易读目录名，例如 `data/books/echo-zone`。
2. 创建每条 Workflow Task 时，把该路径填写到 `workspace_override`。
3. 按 `build`、`character`、`story-plan`、`outline`、`mvp` 的顺序生产。
4. 章节完成后按需运行 `post-hoc` 和 `polish`，继续使用同一路径。

目录名就是本地书籍身份。移动、复制或备份整个目录即可迁移、复制或备份一本书。

## 数据边界

章后归档会把重要物品的持有人、位置、剩余数量、单位和完损状态写入本章的 `confirmed_state.json`，并在 `confirmed_state.md` 中列出章末状态。没有再次出场的物品沿用上次确认的状态，正文未交代的字段显示为未知。作者可在工作台「小说档案 → 连续性 → 重要物品台账」查看同一物品的历次变更。对应文件是 `meta/item_ledger.md`，结构化全书记录在 `archive/item_ledger.json`。

在作品目录运行脚本库的 `story_support.py items --chapter 0016 --query "鱼钥"` 可按编号、名称或别名查第 16 章结束时的状态、最近确认章节和原文证据。省略章号会查询最近有效归档。写第 17 章时读取此前已确认的物品，即使它上次出现是在第 1 章。旧版归档没有物品字段，按章节顺序重新运行章后归档可补录历史。

- `meta/`、`outline/`、`story/`、`world/` 和 `archive/` 是长期存档。
- `cache/` 保存可审计的中间产物；空间紧张时可以在完成整书备份后再清理。
- Script Library 只允许工作区内相对路径，拒绝绝对路径和 `..` 路径穿越。
- DeterminFlow 自己仍会管理 Workflow Task 状态；笔枢不读取或保存 Core 的 Task ID。
