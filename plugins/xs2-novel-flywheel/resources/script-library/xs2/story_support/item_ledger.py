"""Chapter-end possessions and the book-wide history derived from verified snapshots."""
import math
import re


FIELDS = ("holder", "location", "quantity", "unit", "condition")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def apply_changes(previous, changes, chapter, resolve_evidence):
    if not isinstance(changes, list):
        raise ValueError("物品变化必须是数组。")
    items = {row["id"]: row for row in previous}
    changed = set()
    existing_names = {row["name"]: row["id"] for row in previous}
    for patch in changes:
        if not isinstance(patch, dict):
            raise ValueError("物品变化格式无效。")
        key = patch.get("id")
        if not isinstance(key, str) or not re.fullmatch(r"[\w-]{1,80}", key) or key in changed:
            raise ValueError("物品需要稳定编号，同章同编号只记录一次章末状态。")
        if patch.keys() - {"id", "name", "aliases", "evidence", *FIELDS}:
            raise ValueError(f"物品 {key} 含有未识别的字段。")
        old = items.get(key, {})
        name = patch.get("name", old.get("name"))
        if not _text(name) or (old and name != old["name"]):
            raise ValueError(f"物品 {key} 需要明确名称，改称请添加别名。")
        name = name.strip()
        if name in existing_names and existing_names[name] != key:
            raise ValueError(f"物品 {name} 已有编号；不同实物或分批存放请使用可区分的名称。")
        aliases = patch.get("aliases", [])
        if not isinstance(aliases, list) or not all(_text(alias) for alias in aliases):
            raise ValueError(f"物品 {key} 的别名须为名称数组。")
        row = {**dict.fromkeys(FIELDS), **old, "id": key, "name": name,
               "aliases": list(dict.fromkeys([*old.get("aliases", []), *(a.strip() for a in aliases)]))}
        for field in FIELDS:
            if field not in patch:
                continue
            value = patch[field]
            if field == "quantity" and value is not None:
                if type(value) not in (int, float) or value < 0 or (type(value) is float and not math.isfinite(value)):
                    raise ValueError(f"物品 {key} 的章末数量须为非负数或 null。")
            elif value is not None and not _text(value):
                raise ValueError(f"物品 {key} 的 {field} 须为明确文字或 null。")
            row[field] = value.strip() if isinstance(value, str) else value
        if "holder" in patch and old.get("holder") != row["holder"] and "location" not in patch:
            row["location"] = None
        if row["quantity"] == 0:
            for field in ("holder", "location"):
                if field not in patch:
                    row[field] = None
        evidence = resolve_evidence(patch.get("evidence"), f"物品 {name} 缺少本章正文依据。")
        if row != old:
            items[key] = {**row, "source_chapter": chapter, "evidence": evidence}
        changed.add(key)
        existing_names[name] = key
    return list(items.values())


def opening_items(states, scene_time):
    if not states:
        return []
    rows = states[-1].get("items", [])
    if scene_time is not None:
        # A later-set chapter may have contributed inherited fields to a row
        # subsequently touched in a flashback. Suppress temporally uncertain rows.
        uncertain = {row["id"] for state in states
                     if type(state.get("world_time_key")) is not int or state["world_time_key"] > scene_time
                     for row in state.get("items", []) if row["source_chapter"] == state["chapter"]}
        rows = [row for row in rows if row["id"] not in uncertain]
    return [{k: v for k, v in row.items() if k != "evidence"} for row in rows]


def book_history(states):
    history = {}
    chapters = []
    for state in states:
        if "items" not in state:
            continue
        chapter = state["chapter"]
        chapters.append(chapter)
        for row in state["items"]:
            if row["source_chapter"] == chapter:
                history.setdefault(row["id"], []).append(row)
    return {"chapters": chapters, "history": history}


def _cell(value):
    if value is None:
        return "未知"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _state_cells(row):
    quantity = _cell(row["quantity"])
    if row["quantity"] is not None and row["unit"]:
        quantity += _cell(row["unit"])
    return f"{_cell(row['holder'])} | {_cell(row['location'])} | {quantity} | {_cell(row['condition'])}"


def state_markdown(rows):
    lines = ["| 物品 | 持有人 | 位置 | 数量 | 完损状态 | 最近确认章 |", "| --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        lines.append(f"| {_cell(row['name'])} | {_state_cells(row)} | {row['source_chapter']} |")
    return "\n".join(lines)


def history_markdown(book):
    lines = ["# 重要物品台账", ""]
    if not book["chapters"]:
        return "\n".join(lines + ["暂无已核对物品的章节。"])
    lines += [f"最近归档为第 {int(book['chapters'][-1])} 章。已归档章节沿用上一次确认的状态。", ""]
    if not book["history"]:
        return "\n".join(lines + ["尚未确认重要物品。"])
    for key, history in book["history"].items():
        row = history[-1]
        lines += [f"## {row['name']}（{key}）", ""]
        if row["aliases"]:
            lines += ["别名：" + "、".join(row["aliases"]), ""]
        lines += ["| 变更章 | 持有人 | 位置 | 数量 | 完损状态 |",
                  "| --- | --- | --- | --- | --- |"]
        for row in history:
            chapter = row["source_chapter"]
            lines.append(f"| [{chapter}](../story/{chapter}/chapter.md) | {_state_cells(row)} |")
        lines.append("")
    return "\n".join(lines)
