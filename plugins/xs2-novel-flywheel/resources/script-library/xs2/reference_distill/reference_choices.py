"""Stable, explicit style/conflict choices; source evidence never becomes instructions."""
import hashlib
import importlib.util
import json
import re
from pathlib import Path


DIMENSION_SCOPES = {
    'structure': ('story-plan', 'outline'),
    'voice': ('character', 'mvp', 'polish'),
    'topic': ('novel-advisor',),
    'case': ('novel-advisor', 'story-plan', 'outline', 'mvp'),
    'pacing': ('outline', 'mvp'),
    'layout': ('mvp', 'export'),
    'expression': ('mvp', 'polish'),
}
DIMENSION_NAMES = {'structure': '结构', 'voice': '语感', 'topic': '选题', 'case': '案例写法',
                   'pacing': '节奏', 'layout': '排版', 'expression': '表达习惯'}
RHYTHM_FIELDS = {'target_emotion': '目标情绪', 'use_when': '适用场面', 'reader_expectation': '读者期待',
                 'build': '蓄势', 'payoff': '兑现', 'next_hook': '余波或后续期待', 'avoid_when': '不宜采用的场面'}


def rhythm_pattern(item):
    pattern = item.get('rhythm_pattern')
    if item.get('dimension') != 'pacing' or not isinstance(pattern, dict):
        return {}
    return {key: pattern[key].strip() for key in RHYTHM_FIELDS
            if isinstance(pattern.get(key), str) and pattern[key].strip()}


def rhythm_note(pattern, guidance):
    summary = '；'.join(pattern.get(k, '') for k in ('reader_expectation', 'build', 'payoff', 'next_hook'))
    lines = [guidance] if guidance and guidance != summary else []
    lines.extend(f'{RHYTHM_FIELDS[key]}：{value}' for key, value in pattern.items())
    return '\n'.join(lines)


def copied_opening_preference(preference, opening):
    """Recognize the unedited, generated copy stored in older chapter preferences."""
    if not opening:
        return False
    prefix = f"本章专用的已核验开篇参考（{opening['candidate_id']}），按本章所需选用："
    if not preference.startswith(prefix):
        return False
    saved = preference[len(prefix):].strip().splitlines()
    verified = rhythm_note(opening['rhythm_pattern'], '').splitlines()
    return sorted(saved) == sorted(verified)


def mechanism_scopes(item):
    scopes = item.get('scopes') or ()
    dimension = item.get('dimension')
    if not dimension:
        return tuple(scopes)
    supported = DIMENSION_SCOPES[dimension]
    return tuple(stage for stage in supported if stage in scopes) or supported


def active_blueprint(root):
    root = Path(root).resolve()
    active = root / 'learning/active.json'
    if not active.is_file():
        return {}, {}
    if not active.resolve().is_relative_to(root):
        raise ValueError('采用记录越出本书工作区')
    entry = json.loads(active.read_text(encoding='utf-8-sig'))
    relative = Path(entry['blueprint_path'])
    target = (root / relative).resolve()
    if relative.is_absolute() or not target.is_relative_to(root / 'learning/blueprints'):
        raise ValueError('采用蓝图路径无效')
    blueprint = json.loads(target.read_text(encoding='utf-8-sig'))
    if fingerprint(blueprint) != entry['blueprint_sha256']:
        raise ValueError('创作蓝图被修改，请重新确认')
    return entry, blueprint


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def text(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "；".join(filter(None, (text(item) for item in value)))
    return ""


def reference_choices(data):
    """IDs ignore evidence/window changes, but distinguish source and rule meaning."""
    source = data.get("source") or {}
    result = {}
    for kind, key in (("style", "style_observations"), ("conflict", "conflict_patterns")):
        choices = []
        for item in data.get(key, []):
            if not isinstance(item, dict):
                continue
            origin = item.get("source") or source
            meaningful = {k: v for k, v in item.items() if k not in {"evidence", "confidence", "source", "choice_id", "support_count"}}
            identifier = kind + "-" + fingerprint([origin.get("text_sha256"), meaningful])[:24]
            if any(choice["choice_id"] == identifier for choice in choices):
                continue
            guidance = text(item.get("transfer_guidance") or item.get("adaptation_guidance"))
            choices.append({**item, "choice_id": identifier, "kind": kind, "source": origin,
                            "title": text(item.get("name") or item.get("rule")) or ("风格特点" if kind == "style" else "冲突递进"),
                            "transfer_guidance": guidance,
                            "requires_adaptation": not bool(guidance) or kind == "conflict"})
        result[kind + "_choices"] = choices
    result["reference_choices_sha256"] = fingerprint([result["style_choices"], result["conflict_choices"]])
    return result


def with_reference_choices(data):
    return {**data, **reference_choices(data)}


# The planner chooses from this book's adapted guidance. Source evidence, source
# character names and the advisor's raw report do not belong to this projection.
def catalog(blueprint, mode=None):
    options = []
    for group, identifier, field in (('mechanisms', 'candidate_id', 'transfer_guidance'),
                                      ('styles', 'choice_id', 'guidance'), ('conflicts', 'choice_id', 'guidance')):
        for row in blueprint.get(group, []):
            scopes = row.get('application_scope') or ['general']
            if isinstance(scopes, str):
                scopes = [scopes]
            if mode and 'general' not in scopes and mode not in scopes:
                continue
            if group == 'mechanisms' and not set(mechanism_scopes(row)).intersection({'outline', 'mvp', 'polish'}):
                continue
            guidance = text(row.get(field))
            if guidance:
                option = {'id': row.get(identifier) or fingerprint(row), 'kind': group, 'guidance': guidance,
                          'limits': text(row.get('constraints') or row.get('limits'))}
                pattern = rhythm_pattern(row)
                if pattern:
                    option['rhythm_pattern'] = pattern
                options.append(option)
    return options


def read_book(root, name):
    root = Path(root).resolve()
    target = (root / name).resolve()
    if not target.is_relative_to(root):
        raise ValueError('参考筛选资料越出本书工作区')
    return target.read_text(encoding='utf-8-sig') if target.is_file() else ''


def chapter_section(text, chapter):
    """Extract only the current chapter, including nested scene headings."""
    headings = list(re.finditer(r'^([#]{1,6})[ \t]+([^\n]+)', text, re.M))
    sections = []
    active_level = None
    for index, heading in enumerate(headings):
        level = len(heading[1])
        if active_level is not None and level <= active_level:
            active_level = None
        number = re.match(r'(?:第\s*)?(\d+)\s*章\b', heading[2])
        if not number or active_level is not None:
            continue
        active_level = level
        if int(number[1]) == int(chapter):
            end = next((later.start() for later in headings[index+1:] if len(later[1]) <= len(heading[1])), len(text))
            sections.append(text[heading.start():end].strip())
    return '\n\n'.join(sections)


def terms(value):
    result = set(re.findall(r'[a-z0-9]{2,}', value.lower()))
    for span in re.findall(r'[\u3400-\u9fff]+', value):
        result.update(span[i:i+2] for i in range(len(span)-1))
    return result.difference({'人物', '本章', '场景', '本书', '选择', '短篇', '故事', '结尾', '情节', '使用', '读者'})


def ranked(options, signals):
    query = terms(signals)
    scored = []
    for row in options:
        pattern = row.get('rhythm_pattern')
        if pattern:
            fit = terms(pattern.get('use_when', '')) | terms(pattern.get('target_emotion', ''))
            avoid = terms(pattern.get('avoid_when', '')) - fit
            score = max(0, len(query & fit) - len(query & avoid))
        else:
            score = len(query & terms(row['guidance']))
        scored.append((score, row))
    return sorted(scored, key=lambda pair: -pair[0])


def project_scope(root):
    project = json.loads(read_book(root, '.novel-project.json') or '{}')
    values = project.get('values', {})
    mode = 'short_full' if project.get('mode') == 'short' else values.get('conflict_plan_mode')
    return mode, values


def selected_openings(root):
    project = json.loads(read_book(root, '.novel-project.json') or '{}')
    if project.get('mode') != 'serial':
        return '', {}
    refs = json.loads(read_book(root, 'learning/library_refs.json') or '{}')
    library = refs.get('opening_library_id')
    if library not in refs.get('items', []):
        library = refs.get('active_library_id')
    if not library or library not in refs.get('items', []):
        return '', {}
    data = json.loads(read_book(root, 'learning/candidates.json') or '{}')
    return library, data.get('library_openings', {}).get(library, {})


def library_opening(root, chapter):
    if chapter not in ('0001', '0002', '0003'):
        return {}
    library, chapters = selected_openings(root)
    entry = chapters.get(chapter)
    return {**entry, 'library_id': library} if entry else {}


def chapter_catalog(root, blueprint, mode):
    if mode == 'serial_opening' and selected_openings(root)[1]:
        return catalog(blueprint, 'serial_chapter')
    return catalog(blueprint, mode)


def chapter_instruction(root, chapter, values):
    feedback = values.get('author_feedback_file')
    if (not feedback or not chapter or chapter != str(values.get('chapter_number') or '0001').zfill(4)
            or not read_book(root, feedback)):
        return None
    entry = Path(__file__).resolve().parents[1] / 'local_revision/local_revision.py'
    spec = importlib.util.spec_from_file_location('reference_author_feedback', entry)
    local = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(local)
    authored, _, _ = local.feedback_layers(root, feedback)
    return {'chapter': chapter, 'text': authored} if authored.strip() else None


def planner_options(root, signals, chapter=None):
    active, blueprint = active_blueprint(root)
    mode, values = project_scope(root)
    author = {key: values[key] for key in ('premise', 'human_intent', 'world_intent', 'style_intent', 'chapter_ending_mode')
              if values.get(key)}
    instruction = chapter_instruction(root, chapter, values)
    if instruction:
        author['chapter_instruction'] = instruction
    options = chapter_catalog(root, blueprint, mode)
    if len(options) > 18:
        options = [row for _, row in ranked(options, signals + '\n' + '\n'.join(map(str, author.values())))[:18]]
    return {'blueprint_sha256': active.get('blueprint_sha256'), 'author': author, 'options': options}


def validate_ids(ids, options):
    if (not isinstance(ids, list) or any(not isinstance(key, str) for key in ids)
            or len(set(ids)) != len(ids) or len(ids) > 3 or not set(ids) <= {row['id'] for row in options}):
        raise ValueError('每章可选零至三项参考，编号须取自本次规划的候选且不重复')
    return ids


# Historical plans have no author-selected IDs. Keep this filter local to the
# fallback; the planner still needs to see the full range of possible options.
_WEAK_SCENE_TERMS = {
    '需要', '暂时', '信息', '保留', '提前', '当下', '眼前', '动作', '行动',
    '角色', '具体', '内容', '推进', '可以', '通过', '描写', '出现', '表达',
}


def _automatic_references(options, signals):
    """In an unannotated chapter, prefer one grounded suggestion to weak guesses."""
    # Exclude explicit editorial instructions only in the retrieval query.
    # Do not strip general negations such as 他不敢和解 from the actual story.
    positive = re.sub(
        r'(?:不用照搬|无需照搬|不要(?:写|安排|引入|加入|照搬|使用)|避免(?:写|安排|引入|加入|使用)'
        r'|(?:本章不|暂不)(?:写|安排|引入|加入|采用|使用)|本章不(?=[\u3400-\u9fff]{2}[，,。！？!?；;\n]|[\u3400-\u9fff]{2}$))'
        r'[^，,。！？!?；;\n]*', ' ', signals,
    )
    query = {term for term in terms(positive) if '的' not in term} - _WEAK_SCENE_TERMS
    matches = []
    for score, row in ranked(options, positive):
        if score <= 0:
            continue
        if not row.get('rhythm_pattern'):
            # One broad keyword alone is weak evidence, except when the
            # recommendation itself names the situation (e.g. 和解时…).
            guidance = row['guidance']
            shared = query & terms(guidance)
            situation = re.match(r'^([\u3400-\u9fff]{2,8}?)时', guidance)
            if len(shared) < 2 and not (situation and situation[1] in positive and shared):
                continue
            score = len(shared)
        matches.append((score, row['id']))
    if not matches:
        return []
    best = max(score for score, _ in matches)
    leaders = [key for score, key in matches if score == best]
    return leaders if len(leaders) == 1 else []


def chapter_selection(root, chapter, blueprint):
    """Return this chapter's own plan, or a conservative match for historical outlines."""
    if not re.fullmatch(r'\d{4}', chapter):
        raise ValueError('参考筛选需要四位章节编号')
    mode, values = project_scope(root)
    options = chapter_catalog(root, blueprint, mode)
    allowed = {row['id'] for row in options}
    plan = json.loads(read_book(root, f'planning/chapters/{chapter}.json') or '{}')
    if 'reference_ids' in plan:
        allowed.update(row['id'] for row in catalog(blueprint, mode))
        return [key for key in plan['reference_ids'] if key in allowed], 'chapter_plan'
    section = chapter_section(read_book(root, 'outline/near_term_outline.md'), chapter)
    outline = json.loads(read_book(root, 'cache/no/near_term.json') or '{}')
    selection = outline.get('reference_selections', {}).get(chapter)
    # An adopted plot may supply new chapter details without changing the
    # author's explicit decision to omit references for this chapter.
    if selection and selection.get('reference_ids') == []:
        return [], 'outline'
    if not plan and selection and selection.get('chapter_text') and selection['chapter_text'] in section:
        return [key for key in selection['reference_ids'] if key in allowed], 'outline'
    signals = [section, *(str(plan.get(key) or '') for key in
                          ('title', 'intent', 'goal', 'choice', 'conflict', 'turn', 'turning_point', 'emotion',
                           'target_emotion', 'scene_function', 'rhythm', 'payoff', 'outcome'))]
    if mode == 'short_full':
        signals.extend(str(values.get(key) or '') for key in ('premise', 'human_intent', 'source_idea', 'chapter_ending_mode'))
        signals.append(read_book(root, 'meta/story_plan.md'))
        if not section:
            signals.append(read_book(root, 'outline/near_term_outline.md'))
    shortlist = _automatic_references(options, '\n'.join(signals))
    return shortlist, 'scene_match'


def selected_guidance(root, chapter):
    _, blueprint = active_blueprint(root)
    if not blueprint:
        return []
    picked, _ = chapter_selection(root, chapter, blueprint)
    notes = []
    for row in catalog(blueprint):
        if row['id'] not in picked:
            continue
        if row.get('rhythm_pattern'):
            notes.append(rhythm_note(row['rhythm_pattern'], row['guidance']))
        elif row['kind'] in ('styles', 'conflicts'):
            notes.append(row['guidance'])
    return notes
