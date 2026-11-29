"""Read and gate a frozen opening trilogy using the current polish candidate where present."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import re

CHAPTERS = ('0001', '0002', '0003')
DIMENSIONS = ('expectation', 'build', 'payoff', 'next_hook')
REPORT = 'quality/golden-three.json'


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


archive = load_module('golden_archive', 'story_support/archive_store.py')
length = load_module('golden_length', 'console_service/length_quality.py')


class InvalidReading(ValueError):
    pass


def snapshot(root, chapter, task):
    project = archive.path(root, '.novel-project.json')
    state = json.loads(project.read_bytes()) if project.is_file() else {}
    mode = state.get('mode')
    short = mode == 'short' if mode else state.get('values', {}).get('conflict_plan_mode') == 'short_full'
    if chapter not in CHAPTERS or short:
        return [], {}
    chapters, paths = [], {}
    for number in CHAPTERS:
        relative = (length.handoff().work_body(root, chapter, task) if number == chapter
                    else f'story/{number}/chapter.md')
        path = archive.path(root, relative)
        if not path.is_file():
            if number > chapter:
                return [], {}
            raise ValueError(f'前三章连读缺少第{number}章正文')
        raw = path.read_bytes()
        manuscript = raw.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
        if not length.count_prose(manuscript):
            if number > chapter:
                return [], {}
            raise ValueError(f'前三章连读第{number}章缺少有效正文')
        digest = hashlib.sha256(raw).hexdigest()
        paths[relative] = digest
        chapters.append({'chapter': number, 'sha256': digest, 'manuscript': manuscript})
    return chapters, paths


def checked_text(row, key):
    value = row.get(key) if isinstance(row, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise InvalidReading(f'前三章连读缺少 {key}')
    return value.strip()


def anchor(source, quote):
    body = source['manuscript']
    start = body.find(quote)
    if start < 0 or body.find(quote, start + 1) >= 0 or not length.count_prose(quote):
        raise InvalidReading(f"前三章连读引文须唯一定位到第{source['chapter']}章正文：{quote}")
    line_start = body.rfind('\n', 0, start) + 1
    line = body[line_start:].split('\n', 1)[0].strip()
    if line.startswith('#') or (not body[:line_start].strip() and length._TITLE.fullmatch(line)):
        raise InvalidReading('前三章连读引文应取自正文段落')
    return {'chapter': source['chapter'], 'line': body.count('\n', 0, start) + 1,
            'offset': start, 'quote': quote}


def outcome(row, allowed, failing):
    status = checked_text(row, 'status')
    if status not in allowed:
        raise InvalidReading('前三章连读评语状态无效')
    return {'status': status, 'revision': checked_text(row, 'revision') if status == failing else ''}


def validate(raw, sources):
    if not isinstance(raw, dict) or not isinstance(raw.get('chapters'), list) or len(raw['chapters']) != 3:
        raise InvalidReading('前三章连读须按顺序逐章评估三章正文')
    if not isinstance(raw.get('transitions'), list) or len(raw['transitions']) != 2:
        raise InvalidReading('前三章连读须评估两次跨章承接')
    chapters, links = [], []
    for source, row in zip(sources, raw['chapters']):
        number = source['chapter']
        if checked_text(row, 'chapter') != number:
            raise InvalidReading('前三章连读须按顺序覆盖三章')
        item = {'chapter': number, **outcome(row, ('pass', 'revise'), 'revise')}
        for dimension in DIMENSIONS:
            data = row.get(dimension)
            quote = checked_text(data, 'quote')
            item[dimension] = {'quote': quote, 'reading': checked_text(data, 'reading'), 'anchor': anchor(source, quote)}
        chapters.append(item)
    for before, after, row in zip(sources, sources[1:], raw['transitions']):
        if checked_text(row, 'from') != before['chapter'] or checked_text(row, 'to') != after['chapter']:
            raise InvalidReading('前三章连读须依次核对第1→2、2→3章')
        promise, response = checked_text(row, 'promise_quote'), checked_text(row, 'response_quote')
        links.append({'from': before['chapter'], 'to': after['chapter'], 'promise_quote': promise,
                      'promise_anchor': anchor(before, promise), 'response_quote': response,
                      'response_anchor': anchor(after, response), 'reading': checked_text(row, 'reading'),
                      **outcome(row, ('paid', 'deferred', 'broken'), 'broken')})
    return {'schema': 1, 'sources': {s['chapter']: s['sha256'] for s in sources},
            'chapters': chapters, 'transitions': links,
            'verdict': 'revise' if any(r['revision'] for r in chapters + links) else 'pass'}


def current_report(root, sources):
    path = archive.path(root, REPORT)
    if path.is_file():
        report = json.loads(path.read_bytes())
        if isinstance(report, dict) and report.get('sources') == {s['chapter']: s['sha256'] for s in sources}:
            verified = validate(report, sources)
            if all(report.get(k) == v for k, v in verified.items()):
                return report
    return None


def run(root, action, chapter, task):
    length.chapter_number(chapter)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', task):
        raise ValueError('前三章连读缺少有效任务编号')
    directory = f'cache/golden-three/{chapter}/{task}'
    input_name = directory + '/input.json'
    input_path = archive.path(root, input_name)
    raw_name = directory + '/review-raw.json'
    sources, paths = snapshot(root, chapter, task)
    packet = {'chapters': sources}
    if input_path.is_file() and json.loads(input_path.read_bytes()) != packet:
        raise ValueError('前三章连读正文在本次审稿过程中已有变化，请重新发起审稿')
    if action == 'prepare':
        if not input_path.is_file():
            archive.atomic(root, input_name, json.dumps(packet, ensure_ascii=False, indent=2))
        mode = 'skip' if not sources else 'reuse' if current_report(root, sources) else 'read'
        return {'golden_mode': mode, 'golden_input': input_name, 'golden_raw_path': raw_name}
    if not input_path.is_file():
        if action == 'finish' and not sources:
            return {}  # Selected schemes may omit this review outside the opening trilogy.
        raise ValueError('前三章连读缺少本任务冻结的正文')
    if action == 'bypass':
        return {}  # The workflow joins here only after checking this task's frozen input.
    if action == 'commit':
        if not sources:
            raise ValueError('前三章连读当前没有三章可供提交')
        report = validate(json.loads(archive.path(root, raw_name).read_bytes()), sources)
        report.update(task_id=task, reviewed_paths=list(paths))
        archive.publish_views(root, lambda write: write(root, REPORT, report), lambda: paths)
    elif sources:
        report = current_report(root, sources)
        if not report:
            raise ValueError('前三章连读缺少与当前三章正文一致的有效报告')
        if report['verdict'] != 'pass':
            repairs = [f"第{r.get('chapter') or r['from'] + '→' + r['to']}章：{r['revision']}"
                       for r in report['chapters'] + report['transitions'] if r['revision']]
            raise ValueError('前三章连读待修（' + REPORT + '）：' + '；'.join(repairs))
    return {}
