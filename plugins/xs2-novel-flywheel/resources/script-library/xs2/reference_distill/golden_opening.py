"""Source-specific opening readings and the portable pacing mechanisms they support."""
import html
import json

from reference_distill import digest, evidence_position, load, manifest, path, save, text_field
from source_chapters import CHAPTER_HEADING, chapter_number


ROOT = "learning/cache/opening"
REPORT = "learning/dna/golden_opening.json"
BEATS = {
    "reader_expectation": "读者在等什么",
    "build": "作者怎样铺垫或加压",
    "payoff": "这一章兑现了什么",
    "next_hook": "章末留下什么新期待",
}
PATTERN_FIELDS = (*BEATS, "target_emotion", "use_when", "avoid_when")
INSTRUCTIONS = (
    "只阅读 passages 内的原文。分别解释四拍：读者在等什么，哪一动作或信息逐步推高期待，"
    "哪一具体变化给了怎样的情绪兑现，以及章末留下什么新期待。每一拍独立判断，每拍提交"
    "{status:'observed',reading:'具体解读和证据之间的关系',excerpt:'本章逐字原文'}。"
    "摘录至多300字，重复的摘录请延长或给出准确的全书 source_start/source_end 字符位置。"
    "如果某拍没有出现、仍被推迟或可见原文不足，解释目前能确认什么；无法证实时用"
    "{status:'unobserved',reading:'具体局限'}。部分阅读不能推断未提供段落。"
    "另判断这组动作能否构成可迁移的情绪节奏。四拍均有依据时，提炼其抽象动作、目标情绪、"
    "何种场景适用和何时应避开；可跨题材使用，去掉专名、对白、道具、情节和原句。"
    "有独立写作价值才填 candidate，否则填 null。application_scope 为 general 或 serial_opening。"
    "返回单一 JSON：chapter_id, packet_sha256, beats（键见 beat_questions）, candidate（null 或"
    "{mechanism,application_scope,rhythm_pattern}，rhythm_pattern 含 pattern_fields 列出的七个非空字符串）。"
)


def packets(data, raw):
    if data.get("source_mode") not in {"serial_chapters", "serial_full"}:
        return []
    result = {}
    for chapter in data.get("chapters", []):
        number = chapter_number(chapter["title"])
        if number not in (1, 2, 3) or number in result:
            continue
        start, end = chapter["start"], chapter["end"]
        heading = CHAPTER_HEADING.match(raw, start, end)
        if heading and chapter_number(heading["title"]) == number:
            start = heading.end()
        if not raw[start:end].strip():
            continue
        spans = [(start, end)]
        if end - start > 30000:
            middle = (start + end) // 2
            spans = [(start, start + 10000), (middle - 5000, middle + 5000), (end - 10000, end)]
        packet = {"chapter_id": chapter["id"], "chapter_number": number, "title": chapter["title"],
                  "run_id": data["run_id"], "source_sha256": data["source"]["text_sha256"],
                  "coverage": "full_chapter" if len(spans) == 1 else "opening_middle_end_excerpts",
                  "passages": [{"source_start": a, "source_end": b, "text": raw[a:b]} for a, b in spans],
                  "instructions": INSTRUCTIONS, "beat_questions": BEATS, "pattern_fields": PATTERN_FIELDS}
        result[number] = {**packet, "packet_sha256": digest(packet)}
        if len(result) == 3:
            break
    return [result[n] for n in sorted(result)]


def receipt(packet):
    filename = f"{ROOT}/{packet['chapter_id']}.validated.json"
    try:
        record = load(filename)
        checksum = record.pop("validated_sha256")
        if record["packet_sha256"] == packet["packet_sha256"] and digest(record) == checksum:
            return record
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        pass
    return None


def prepare(args):
    data, raw = manifest()
    pending = []
    for packet in packets(data, raw):
        cid = packet["chapter_id"]
        save(f"{ROOT}/{cid}.packet.json", packet)
        if receipt(packet) is None:
            pending.append(cid)
            save(f"{ROOT}/{cid}.feedback.md", "")
    save(f"{ROOT}/plan.json", {"run_id": data["run_id"], "source_sha256": data["source"]["text_sha256"]})
    print(f"<WF_VAR>opening_chapter_ids:{json.dumps(pending)}</WF_VAR>")
    print(f"<script_out>黄金三章有 {len(pending)} 章待核对。</script_out>")


def check_beat(row, packet, raw, windows):
    if not isinstance(row, dict):
        raise ValueError("每一拍须有状态和具体解读")
    reading = text_field(row, "reading", 400)
    if row.get("status") == "unobserved":
        return {"status": "unobserved", "reading": reading}
    if row.get("status") != "observed":
        raise ValueError("四拍状态只能为 observed 或 unobserved")
    cid = packet["chapter_id"]
    passages = packet["passages"]
    chapter = {"window_id": cid, "source_start": passages[0]["source_start"],
               "source_end": passages[-1]["source_end"]}
    start, end, quote, _ = evidence_position({**row, "window_id": cid}, chapter, raw)
    if not any(p["source_start"] <= start < end <= p["source_end"] for p in passages):
        raise ValueError("证据超出已阅读的段落")
    window = next((w for w in windows if w["source_start"] <= start < end <= w["source_end"]), None)
    if window is None:
        raise ValueError("请缩短摘录，使其位于一个来源窗口内")
    return {"status": "observed", "reading": reading, "evidence": {"chapter_id": cid,
            "window_id": window["window_id"], "source_start": start, "source_end": end,
            "excerpt": quote, "reason": reading}}


def rhythm_candidate(item, beats, raw):
    if item is None:
        return None
    if not isinstance(item, dict) or not isinstance(item.get("rhythm_pattern"), dict):
        raise ValueError("请提供可迁移的情绪节奏，或将 candidate 设为 null")
    if any(beat["status"] != "observed" for beat in beats.values()):
        raise ValueError("原文不足以支撑完整四拍，请将 candidate 设为 null")
    mechanism = text_field(item, "mechanism", 100)
    pattern = {key: text_field(item["rhythm_pattern"], key, 160) for key in PATTERN_FIELDS}
    scope = item.get("application_scope")
    if scope not in ("general", "serial_opening"):
        raise ValueError("节奏适用范围须为 general 或 serial_opening")
    evidence = [beat["evidence"] for beat in beats.values()]
    for value in [mechanism, *pattern.values()]:
        if (any(proof["excerpt"] in value for proof in evidence if len(proof["excerpt"]) >= 4)
                or any(value[i:i + 20] in raw for i in range(len(value) - 19))):
            raise ValueError("节奏候选含来源原句，请抽象为可迁移的写法")
    semantic = {"mechanism": mechanism, "dimension": "pacing", "layer": "structure",
                "transfer_guidance": "；".join(pattern[k] for k in BEATS),
                "constraints": [pattern["use_when"], pattern["avoid_when"]], "scopes": ["outline", "mvp"],
                "application_scope": [scope], "rhythm_pattern": pattern}
    return {"candidate_id": "mechanism-" + digest(semantic)[:20], **semantic,
            "confidence": "medium", "evidence": evidence}


def validate(args):
    data, raw = manifest()
    packet = next((p for p in packets(data, raw) if p["chapter_id"] == args.chapter_id), None)
    if packet is None:
        raise ValueError("未知的开篇章号")
    prefix = f"{ROOT}/{args.chapter_id}"
    try:
        reply = load(prefix + ".reply.json")
        if not isinstance(reply, dict) or any(reply.get(k) != packet[k] for k in ("chapter_id", "packet_sha256")):
            raise ValueError("回复与原文阅读包不一致")
        if not isinstance(reply.get("beats"), dict) or set(reply["beats"]) != set(BEATS):
            raise ValueError("请逐项提交四拍")
        beats = {k: check_beat(reply["beats"][k], packet, raw, data["windows"]) for k in BEATS}
        candidate = rhythm_candidate(reply["candidate"], beats, raw)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        message = f"请核对本章原文并重新提交完整 JSON。{exc}"
        save(prefix + ".feedback.md", message)
        print(f'<WF_REJECT_UPSTREAM target="agent_golden_opening">{html.escape(message)}</WF_REJECT_UPSTREAM>')
        return
    record = {k: packet[k] for k in ("chapter_id", "chapter_number", "title", "coverage", "packet_sha256")}
    record.update(beats=beats, candidate=candidate)
    save(prefix + ".validated.json", {**record, "validated_sha256": digest(record)})
    print(f"<script_out>已核对第 {packet['chapter_number']} 章四拍。</script_out>")


def collect(data, raw, required):
    binding = {"run_id": data.get("run_id"), "source_sha256": data["source"]["text_sha256"]}
    if not path(f"{ROOT}/plan.json").is_file() or load(f"{ROOT}/plan.json") != binding:
        if required:
            raise ValueError("请先准备本次黄金三章阅读包")
        return None, []
    if data["source_mode"] not in ("serial_full", "serial_chapters"):
        return None, []
    chapters, candidates = [], []
    for packet in packets(data, raw):
        checked = receipt(packet)
        if checked is None:
            raise ValueError("黄金三章原文未核验：" + packet["chapter_id"])
        candidate = checked.pop("candidate")
        if candidate:
            checked["candidate_id"] = candidate["candidate_id"]
            candidates.append(candidate)
        chapters.append(checked)
    return {"schema": "xs2.reference.golden_opening.v1", **binding, "chapters": chapters,
            "missing_chapters": [n for n in (1, 2, 3) if n not in {r["chapter_number"] for r in chapters}]}, candidates


def markdown(report):
    lines = ["## 黄金三章"]
    for chapter in report["chapters"]:
        lines.append("### " + chapter["title"])
        if chapter["coverage"] != "full_chapter":
            lines.append("超长章仅读取章首、中段和章末，以下判断限于可见原文。")
        for key, label in BEATS.items():
            beat = chapter["beats"][key]
            proof = beat.get("evidence")
            suffix = f'（据「{proof["excerpt"]}」）' if proof else "（证据不足）"
            lines.append(f"- {label}：{beat['reading']}{suffix}")
    if report["missing_chapters"]:
        lines.append("未能确认原书章号：" + "、".join(map(str, report["missing_chapters"])))
    return "\n".join(lines)
