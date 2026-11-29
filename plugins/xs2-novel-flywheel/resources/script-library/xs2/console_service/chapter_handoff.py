"""Versioned chapter handoff. The caller holds the book's production write lease."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


def locations(chapter, task):
    if not re.fullmatch(r'[0-9]{4}', chapter) or not re.fullmatch(r'[A-Za-z0-9_-]+', task):
        raise ValueError('章节或任务编号无效')
    return f'cache/chapter-handoff/{chapter}/current.json', f'cache/chapter-handoff/{chapter}/{task}'


def file(root, relative):
    path = (Path(root) / relative).resolve()
    if not path.is_relative_to(Path(root).resolve()):
        raise ValueError('章节交接文件超出本书目录')
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def read(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def save(path, value):
    write(path, (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode())


def work_body(root, chapter, task=None):
    formal = f'story/{chapter}/chapter.md'
    task = task or os.environ.get('TASK_ID')
    if not task:
        return formal
    _, folder = locations(chapter, task)
    return folder + '/chapter.md' if file(root, folder + '/input.json').is_file() else formal


def start(root, stage, chapter, task, *, length_continuation=None):
    marker, folder = locations(chapter, task)
    pointer = file(root, marker)
    current = read(pointer)
    owner = str(Path(root).resolve())
    formal = file(root, f'story/{chapter}/chapter.md')
    base = digest(formal)
    if current and current['phase'] != 'published' and current['book'] != owner:
        raise ValueError('待核稿来自另一作品目录，请在写手交稿的作品中继续')
    if stage == 'mvp':
        if current.get('writer') != task:
            save(pointer, {'book': owner, 'chapter': chapter, 'writer': task, 'phase': 'writing', 'base': base})
        return
    if stage != 'polish':
        return
    proof = file(root, folder + '/input.json')
    if proof.is_file():
        if current.get('polish') != task:
            raise ValueError('本章已有更新的润色任务')
        return
    if current.get('phase') == 'writing':
        raise ValueError('本章新稿尚未完成写作交接，不能取旧正文润色')
    pending = bool(current and current['phase'] != 'published')
    if pending:
        writer = current.get('writer')
        source = file(root, current['source'])
        if current['base'] != base or digest(source) != current['source_sha256']:
            raise ValueError('写手交稿或原正式稿在交接后有变化')
    else:
        writer, source = None, formal
    if not source.is_file() or not source.read_bytes().strip():
        raise ValueError('没有可供润色的本章交稿')
    binding = {'book': owner, 'chapter': chapter, 'writer': writer, 'polish': task, 'base': base,
               'source': source.relative_to(root).as_posix(), 'source_sha256': digest(source)}
    previous = current.get('polish') if pending else None
    if previous:
        _, older = locations(chapter, previous)
        reviewed = file(root, older + '/chapter.md')
        report_path = file(root, older + '/review.json')
        report = read(report_path)
        if report and report.get('verdict') != 'pass':
            proof_before = read(file(root, older + '/input.json'))
            if (not proof_before or any(current.get(k) != v for k, v in proof_before.items())
                    or report.get('requires_scope_confirmation')
                    or report.get('revision_scope', {}).get('mode') != 'unrestricted'
                    or report.get('chapter_number') != chapter
                    or report.get('review_binding', {}).get('task_id') != previous
                    or not reviewed.is_file() or report.get('body_sha256') != digest(reviewed)):
                raise ValueError('上一轮审核的正文或返修范围无法确认')
            binding['revision_from'] = previous
            binding['revision_report_sha256'] = digest(report_path)
            binding['revision_body_sha256'] = digest(reviewed)
            source = reviewed
        elif not report and length_continuation:
            returned=read(file(root,older+'/editor-return.json'))
            if (current.get('editor_candidate_findings') and not report
                    and digest(reviewed)==current.get('length_source_sha256')):
                recovered=reviewed.read_bytes().decode('utf-8'),{'actual':current['length_source_count'],'status':'pass'}
                binding['editor_candidate_findings']=current['editor_candidate_findings']
            elif returned:
                actual=read(file(root,f'cache/local-revision/{previous}/review.json'))
                report_sha=hashlib.sha256(json.dumps(actual,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
                if (returned['task']!=previous or returned['chapter']!=chapter or not actual
                        or report_sha!=returned['review_sha256'] or returned['source_sha256']!=digest(reviewed)
                        or hashlib.sha256(returned['body'].encode()).hexdigest()!=returned['sha256']
                        or returned['measurement']['body_sha256']!=returned['sha256']):
                    raise ValueError('留存的润色候选与独立审读意见不符')
                recovered=returned['body'],returned['measurement']
                binding['editor_findings']=returned['findings']
            else:
                recovered = length_continuation(root, chapter, previous, reviewed)
                if recovered is not None and current.get('editor_findings') and recovered[1]['status']=='pass':
                    binding['editor_candidate_findings']=current['editor_findings']
            if recovered is None and current.get('length_source_sha256') and digest(reviewed)==current['length_source_sha256']:
                recovered=(reviewed.read_bytes().decode('utf-8'),{'actual':current['length_source_count']})
                if current.get('editor_findings'):
                    binding['editor_findings']=current['editor_findings']
            if recovered is not None:
                body, measurement = recovered
                snapshot = file(root, folder + '/length-source.md')
                write(snapshot, body.encode('utf-8'))
                binding.update(length_from=previous, length_source_sha256=digest(snapshot),
                               length_source_count=measurement['actual'])
                source = snapshot
    write(file(root, folder + '/chapter.md'), source.read_bytes())
    save(pointer, {**binding, 'phase': 'polishing'})
    save(proof, binding)


def finish_writer(root, chapter, task):
    marker, folder = locations(chapter, task)
    current = read(file(root, marker))
    source = file(root, folder + '/writer.md')
    if current.get('writer') != task or not source.is_file() or not source.read_bytes().strip():
        raise ValueError('写作任务尚未交付本章新稿')
    save(file(root, marker), {**current, 'phase': 'written', 'source': folder + '/writer.md',
                              'source_sha256': digest(source)})


def publish(root, chapter, task):
    marker, folder = locations(chapter, task)
    pointer = file(root, marker)
    current = read(pointer)
    binding = read(file(root, folder + '/input.json'))
    candidate = file(root, folder + '/chapter.md')
    result = digest(candidate)
    report_path = file(root, folder + '/review.json')
    report = read(report_path)
    formal = file(root, f'story/{chapter}/chapter.md')
    if (not binding or current.get('polish') != task or current.get('book') != str(Path(root).resolve())
            or any(current.get(key) != value for key, value in binding.items()) or not result
            or report.get('chapter_number') != chapter or report.get('body_sha256') != result
            or report.get('review_binding', {}).get('task_id') != task
            or report.get('verdict') != 'pass' or report.get('quality_verdict') != 'pass'
            or report.get('requires_scope_confirmation')):
        raise ValueError('本章当前润色稿尚未通过独立审核，正式书稿未更新')
    if digest(formal) not in (binding['base'], result):
        raise ValueError('正式书稿已有其他修改，请重新核对')
    if binding['writer'] and digest(file(root, binding['source'])) != binding['source_sha256']:
        raise ValueError('已冻结的写手交稿发生变化')
    if formal.is_file() and digest(formal) == binding['base'] and not file(root, folder + '/previous.md').exists():
        write(file(root, folder + '/previous.md'), formal.read_bytes())
    for relative in (f'story/{chapter}/reader_report.json', 'quality/reader_report.json'):
        write(file(root, relative), report_path.read_bytes())
    save(file(root, f'quality/length/{chapter}.json'), report['length_check'])
    write(formal, candidate.read_bytes())
    save(pointer, {**binding, 'phase': 'published', 'approved_sha256': result})
