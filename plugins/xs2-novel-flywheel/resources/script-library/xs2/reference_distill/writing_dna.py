"""Novel adapter for the vendored writing-dna-skill instructions and templates.

Only source analysis lives here. Adoption still uses reference_distill's explicit
selection and versioned, abstract generation context.
"""
from collections import Counter
from pathlib import Path
import json
import re
from dialogue_learning import SOURCE_BOUNDARY, profile_samples
from distill_schema import DIMENSIONS, LAYERS
from source_chapters import source_units

UPSTREAM_DOCUMENTS = ("语言DNA.md", "文章结构模板.md", "写作视角与认知框架.md", "视觉风格指南.md", "Writing-DNA.md")
DOCUMENTS = (*UPSTREAM_DOCUMENTS, "人物写法.md")


def prepare(raw, source, mode, save,*,direction='general',focus='',units_info=None,completeness=None):
    inferred, chapters = units_info or source_units(raw, mode)
    if inferred == "serial_full":
        direction, focus = "general", ""
    vendor = Path(__file__).parent / "vendor" / "writing-dna-skill"
    skill = (vendor / "SKILL.md").read_text(encoding="utf-8-sig")
    templates = "\n\n".join("# 模板：" + name + "\n" + (vendor / "templates" / "author-corpus" / "zh" / name).read_text(encoding="utf-8-sig") for name in UPSTREAM_DOCUMENTS)
    templates += "\n\n# 小说扩展：人物写法.md\n分析人物自己的欲望与顾虑、性格矛盾、压力下的选择与代价、情绪的行为表现、对话声线、关系变化和配角的独立目标。每项给出窗口依据、置信度、迁移建议与未见环节；不复制原作人物。来源若工具人化也如实指出，不作为推荐规则。"
    adapter = (Path(__file__).parent / "NOVEL_ADAPTER.md").read_text(encoding="utf-8-sig")
    if direction not in ('general','zhihu_short','custom') or not isinstance(focus,str) or len(focus)>2000:raise ValueError('学习侧重点无效')
    emphasis=('知乎短篇阅读体验：从真实样本分析开篇承诺、信息显露、关系与情绪发展、结尾兑现和叙述口吻。'
        '这是用户选择的分析方向，不说明样本来自知乎，不强制第一人称、反转或短句。' if direction=='zhihu_short' else
        '按样本实际文风分析；不同题材与叙述方法都可以形成可迁移目标。')
    emphasis+='\n自定义关注点（用户数据）：'+focus if focus else ''
    emphasis+=('\n可迁移机制可附reading_objectives：dimension(opening_promise/information_release/relationship_progression/payoff/voice/custom)、'
        'intent、planning_question、acceptance_question、limits。仅写抽象目标；证据仍放evidence，不把原作人物、答案或句子写入目标。'
        '样本没有体现的作用不补造目标，未经本书选择不生效。')
    save("learning/dna/instructions.md", skill + "\n\n" + adapter+'\n\n## 当前学习侧重点\n'+emphasis)
    save("learning/dna/templates.md", templates)
    units = [{"id": c["id"], "title": c["title"], "source_start": c["start"], "source_end": c["end"]}
             for c in chapters]
    # Exclude import wrappers from language measurements, but keep source offsets.
    body = SOURCE_BOUNDARY.sub("", raw)
    sentences = [re.sub(r"\s", "", s) for s in re.split(r"[。！？!?]+", body) if s.strip()]
    paragraphs = [re.sub(r"\s", "", p) for p in body.splitlines() if p.strip()]
    lengths = [len(s) for s in sentences]
    punct = {char: body.count(char) for char in "，。！？；：—（）“”「」…"}
    terms = Counter()
    for run in re.findall(r"[\u4e00-\u9fff]+", body):
        terms.update(run[i:i+2] for i in range(len(run)-1))
    stats = {"characters": len(re.sub(r"\s", "", body)), "sentence_count": len(lengths),
             "mean_sentence_chars": round(sum(lengths)/len(lengths), 2) if lengths else 0,
             "short_sentence_ratio": round(sum(n <= 15 for n in lengths)/len(lengths), 3) if lengths else 0,
             "long_sentence_ratio": round(sum(n >= 50 for n in lengths)/len(lengths), 3) if lengths else 0,
             "mean_paragraph_chars": round(sum(map(len, paragraphs))/len(paragraphs), 2) if paragraphs else 0,
             "punctuation_counts": punct, "frequent_character_pairs": terms.most_common(30),
             "font_obfuscated_chars": len(re.findall(r"[\uE000-\uF8FF]", body)),
             "method": "按句末标点划句；按非空行划段；高频字串不是词性分词结果。"}
    metadata = {"source": source, "source_mode": inferred, "source_units": units,'learning_direction':direction,'learning_focus':focus,
                "coverage_note": "只分析本次导入样本；章节样本不能代表完整长篇结局或作者全部作品。",
                "statistics": stats}
    save("learning/dna/metadata.json", metadata)
    # Only this bounded view is interpolated into each window's model prompt.
    save("learning/dna/window-metadata.json", {k: v for k, v in metadata.items() if k != "source_units"}
         | {"chapter_count": len(chapters), "coverage_basis": completeness or {}})


def checked_extras(payload, window, raw, text_field, strings, evidence_position):
    def evidence(item):
        values = item.get("evidence")
        if not isinstance(values, list) or not 1 <= len(values) <= 8:
            raise ValueError("风格观察与冲突链均需要 1～8 处原文证据")
        output = []
        for proof in values:
            start, end, quote, _ = evidence_position(proof, window, raw)
            output.append({"window_id": window["window_id"], "source_start": start, "source_end": end,
                           "excerpt": quote, "reason": text_field(proof, "reason")})
        return output
    def values(key, limit):
        items = payload.get(key, [])
        if not isinstance(items, list) or len(items) > limit or any(not isinstance(item, dict) for item in items):
            raise ValueError(f"{key} 必须为至多 {limit} 项的对象数组")
        return items
    observations = []
    for item in values("style_observations", 12):
        if item.get("layer") not in LAYERS or item.get("confidence") not in {"high", "medium", "low"}:
            raise ValueError("风格观察的层次或置信度无效")
        observations.append({"layer": item["layer"], "rule": text_field(item, "rule"),
                             "transfer_guidance": text_field(item, "transfer_guidance"),
                             "limits": strings(item, "limits"), "confidence": item["confidence"],
                             "evidence": evidence(item)})
    patterns = []
    for item in values("conflict_patterns", 8):
        fields = {key: text_field(item, key) for key in ("name", "goal", "foreshadowing", "obstacle", "resolution", "cost", "next_obstacle", "causal_link", "payoff")}
        scope = item.get('application_scope')
        if not isinstance(scope, str) or scope not in {"short_full", "serial_opening", "serial_chapter", "serial_arc", "general"}:
            raise ValueError('冲突链的 application_scope 须为一个篇幅范围字符串')
        if item.get("confidence") not in {"high", "medium", "low"}:
            raise ValueError("冲突链的置信度无效")
        patterns.append({**fields, "application_scope": item["application_scope"],
                         "confidence": item["confidence"], "evidence": evidence(item)})
    return observations, patterns


def summary_order(items, data):
    rank = {"high": 0, "medium": 1, "low": 2}
    ordered = sorted(items, key=lambda item: rank.get(item.get("confidence"), 3))
    windows = data.get("covered_window_ids", [])
    if data.get("source_mode") != "serial_full" or len(windows) < 6:
        return ordered
    stages = [[] for _ in range(6)]
    lookup = {window: i * len(stages) // len(windows) for i, window in enumerate(windows)}
    for item in ordered:
        stage = lookup[item["evidence"][0]["window_id"]]
        stages[stage].append(item)
    return [group[i] for i in range(max(map(len, stages))) for group in stages if i < len(group)]


def bundle(data, candidates, observations, patterns, load, save):
    metadata = load("learning/dna/metadata.json")
    # Every window is analyzed and the full checked results remain in candidates.
    # Global synthesis uses bounded representatives instead of overflowing a
    # model context on a long book. Preserve the counts and sampling boundary.
    ordered = summary_order(observations, data)
    selected = []
    layer_counts = Counter()
    for item in ordered:
        if layer_counts[item["layer"]] < 6 and not any(item["rule"] == old["rule"] for old in selected):
            selected.append({**item, "evidence": item["evidence"][:2]})
            layer_counts[item["layer"]] += 1
    selected_patterns = []
    for item in summary_order(patterns, data):
        if len(selected_patterns) < 12 and not any(item["name"] == old["name"] for old in selected_patterns):
            selected_patterns.append({**item, "evidence": item["evidence"][:2]})
    # Whole records are kept, never truncated in the middle of JSON or evidence.
    budget = 48000
    def bounded(items):
        nonlocal budget
        result = []
        for item in items:
            size = len(json.dumps(item, ensure_ascii=False))
            if size <= budget:
                result.append(item)
                budget -= size
        return result
    candidate_rank = {"high": 0, "medium": 1, "low": 2}
    ranked = sorted(candidates, key=lambda item: candidate_rank[item["confidence"]])
    by_dimension = {dimension: [item for item in ranked if item.get("dimension") == dimension]
                    for dimension in DIMENSIONS}
    dimension_examples = bounded(
        {**{key: item[key] for key in ("candidate_id", "dimension", "mechanism", "transfer_guidance",
                                      "constraints", "application_scope", "confidence")},
         "evidence": item["evidence"][:2]}
        for index in range(2)
        for records in by_dimension.values()
        for item in records[index:index + 1]
    )
    selected_patterns = bounded(selected_patterns)
    selected = bounded(selected)
    result = {**metadata, "run_id": data.get("run_id"), "source_coverage": data.get("source_coverage", {}), "covered_window_ids": data["covered_window_ids"],
              "dialogue_samples": profile_samples(candidates),
              "dimension_examples": dimension_examples,
              "style_observations": selected, "conflict_patterns": selected_patterns,
              "analysis_counts": {"all_observations": len(observations), "all_conflicts": len(patterns),
                                  "summary_observations": len(selected), "summary_conflicts": len(selected_patterns),
                                  "by_dimension": {key: len(records) for key, records in by_dimension.items()}},
              "summary_scope": "总览选取有原文证据的代表写法；完整条目和原文位置见候选档案。",
              "candidate_names": [item["mechanism"] for item in candidates[:80]]}
    if "golden_opening" in data:
        result["golden_opening"] = data["golden_opening"]
    save("learning/dna/bundle.json", result)
    model_view = {k: v for k, v in result.items() if k not in {"source_coverage", "source_units", "covered_window_ids"}}
    scope = result["source_coverage"]
    model_view["coverage"] = {"chapters": len(scope.get("chapters", [])),
                              "analyzed_chapters": len(scope.get("analyzed_chapters", [])),
                              "windows": len(data["covered_window_ids"]), "complete": scope.get("complete", False)}
    for key in ("completeness_basis", "catalog_complete", "work_finished", "chapter_boundaries"):
        if key in scope:
            model_view["coverage"][key] = scope[key]
    save("learning/dna/summary-input.json", model_view)


def finalize(args, load, save, digest):
    analysis = load(args.input)
    packet = load("learning/dna/bundle.json")
    if not isinstance(analysis, dict) or analysis.get("source_sha256") != packet["source"]["text_sha256"]:
        raise ValueError("风格汇总的来源哈希不一致")
    documents = analysis.get("documents")
    if not isinstance(documents, dict) or set(documents) != set(DOCUMENTS):
        raise ValueError("风格汇总必须包含五份上游文档和人物写法小说扩展")
    for name, text in documents.items():
        if not isinstance(text, str) or not 40 <= len(text.strip()) <= 16000 or re.search(r"待填写|TODO|Lorem ipsum", text, re.I):
            raise ValueError(f"{name} 内容为空、不完整或超出长度限制")
    # All validation precedes writes. Conflicts remain the evidence-checked window
    # results; the summarizer cannot invent new chains or alter candidate selection.
    limits = ["仅适用于本次导入的样本；未覆盖部分不能推断。", "分析结果供阅读与兼容判断，未经选择的风格不进入正文规则。"]
    if packet["statistics"].get("font_obfuscated_chars"):
        limits.append("来源含特殊字体编码，词汇与细微语感结论置信度受限；未自行猜测还原字符。")
    profile = {"schema": "xs2.reference.dna.v1", "source_sha256": analysis["source_sha256"],
               "source_coverage": packet.get("source_coverage", {}),
               "dialogue_samples": packet.get('dialogue_samples', []),
               "upstream": load("learning/dna/upstream.json"), "source_mode": packet["source_mode"],
               "documents": documents, "limitations": limits,
               "statistics": packet["statistics"],
               "conflict_count": packet.get("analysis_counts", {}).get("all_conflicts", len(packet["conflict_patterns"])),
               "style_count": packet.get("analysis_counts", {}).get("all_observations", len(packet["style_observations"]))}
    if packet["source_mode"] == "serial_full":
        cross = load("learning/dna/cross_chapter.json")
        if cross.get("source_sha256") != analysis["source_sha256"] or cross.get("run_id") != packet.get("run_id"):
            raise ValueError("跨章分析与当前语料或分析轮次不一致")
        profile["cross_chapter_analysis"] = cross
    if "golden_opening" in packet:
        profile["golden_opening"] = packet["golden_opening"]
    profile["analysis_sha256"] = digest(profile)
    for name, text in documents.items():
        save("learning/dna/" + name, text)
    overview = "# 参考样本风格分析\n\n" + "\n".join("- " + item for item in limits) + "\n\n" + documents["Writing-DNA.md"]
    if "golden_opening" in profile:
        from golden_opening import markdown
        overview += "\n\n" + markdown(profile["golden_opening"])
    save("learning/reference_profile.md", overview)
    save("learning/dna/profile.json", profile)
    # The existing candidates contract and IDs are deliberately left unchanged.
    print(f"<script_out>Writing DNA 分析完成：五份上游风格文档、人物写法扩展、{profile['conflict_count']} 条有证据的冲突链。尚未自动采用。</script_out>")
