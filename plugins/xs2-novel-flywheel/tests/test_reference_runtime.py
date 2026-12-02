import hashlib
import json
from pathlib import Path
import subprocess
import sys
import shutil
import shlex
import random

ROOT = Path(__file__).resolve().parents[1] / 'resources'
SCRIPT = ROOT / 'script-library/xs2/reference_intelligence_helper/reference_intelligence_helper.py'


def run(root, *args):
    return subprocess.run([sys.executable, str(SCRIPT), *args, '--workspace', str(root)],
                          capture_output=True, text=True, encoding='utf-8', cwd=root)


def context(root):
    workflow = json.loads((ROOT / 'workflows/mvp/definition.json').read_text(encoding='utf-8'))
    params = next(node for node in workflow['nodes'] if node['id'] == 'script_smart_context')['node_params']
    source = ROOT / 'script-library' / params['script_group'] / params['script_name']
    # A library executes with its own directory available, never siblings.
    isolated = root / 'isolated-library' / source.name
    if not isolated.exists():
        shutil.copytree(source, isolated)
    defaults = {v['key']: v['default'] for v in workflow['variables']}
    defaults['chapter_number'] = '0001'
    arguments = shlex.split(params['script_args'])
    arguments = [defaults[arg[2:-2]] if arg.startswith('{{') and arg.endswith('}}') else arg
                 for arg in arguments]
    return subprocess.run([sys.executable, str(isolated / (source.name + '.py')), *arguments],
                          capture_output=True, text=True, encoding='utf-8', cwd=root)


def test_every_script_reference_resolves_to_its_actual_entrypoint():
    for path in (ROOT / 'workflows').glob('*/definition.json'):
        for node in json.loads(path.read_text(encoding='utf-8'))['nodes']:
            params = node.get('node_params', {})
            if node.get('node_type') != 'script' or params.get('script_source') != 'library':
                continue
            name = params['script_name']
            entry = ROOT / 'script-library' / params['script_group'] / name / (name + '.py')
            assert entry.is_file(), f'{path.parent.name}:{node["id"]} cannot resolve {entry}'


def test_original_writing_without_references_succeeds(tmp_path):
    for result in [run(tmp_path, 'init'), context(tmp_path)]:
        assert result.returncode == 0, result.stderr or result.stdout
    assert '原创' in (tmp_path / 'learning/context/mvp.md').read_text(encoding='utf-8')
    (tmp_path / 'story/0001').mkdir(parents=True)
    (tmp_path / 'story/0001/chapter.md').write_text('原创正文', encoding='utf-8')
    result = run(tmp_path, 'check-similarity', '--chapter', '0001')
    assert result.returncode == 0, result.stderr or result.stdout
    assert json.loads(result.stdout)['status'] == 'skipped'


def test_context_uses_only_verified_adopted_blueprint(tmp_path):
    learning = tmp_path / 'learning'
    (learning / 'blueprints').mkdir(parents=True)
    (learning / 'candidates.json').write_text(json.dumps({'candidates': [{'name': 'NEVER_AUTO_ADOPT'}]}), encoding='utf-8')
    (learning / 'recommendations.json').write_text(json.dumps({'recommendations': [{'name': 'NEVER_AUTO_ADOPT'}]}), encoding='utf-8')
    blueprint = {'mechanisms': [{'mechanism': 'SELECTED_ONLY', 'transfer_guidance': 'approved guidance', 'scopes': ['mvp']}]}
    digest = hashlib.sha256(json.dumps(blueprint, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    (learning / 'blueprints/v0001.json').write_text(json.dumps(blueprint), encoding='utf-8')
    (learning / 'active.json').write_text(json.dumps({'version': 1, 'blueprint_path': 'learning/blueprints/v0001.json', 'blueprint_sha256': digest}), encoding='utf-8')
    (tmp_path / 'outline').mkdir()
    (tmp_path / 'outline/near_term_outline.md').write_text('### 第1章 · approved guidance', encoding='utf-8')
    result = context(tmp_path)
    assert result.returncode == 0, result.stderr or result.stdout
    text = (learning / 'context/mvp.md').read_text(encoding='utf-8')
    assert 'SELECTED_ONLY' in text and 'NEVER_AUTO_ADOPT' not in text
    blueprint['mechanisms'][0]['transfer_guidance'] = 'tampered'
    (learning / 'blueprints/v0001.json').write_text(json.dumps(blueprint), encoding='utf-8')
    assert context(tmp_path).returncode != 0


def test_adopted_chapter_supplies_a_resolvable_writer_brief(tmp_path, monkeypatch):
    monkeypatch.setenv('TASK_ID', 'task-preview')
    (tmp_path / 'planning/chapters').mkdir(parents=True)
    (tmp_path / '.novel-project.json').write_text(json.dumps({
        'title': '测试书', 'values': {'style_intent': '措辞具体', 'world_direction': 'FUTURE_SECRET'}
    }), encoding='utf-8')
    (tmp_path / 'planning/writer_preferences.json').write_text(json.dumps({
        'chapters': {'0001': ['未透露姓名'], '0002': ['FUTURE_SECRET']}
    }), encoding='utf-8')
    assert 'single_writer_context:' not in context(tmp_path).stdout
    (tmp_path / 'planning/chapters/0001.json').write_text(
        json.dumps({'title': '开篇', 'goal': '两人仍被困'}), encoding='utf-8')
    result = context(tmp_path)
    assert result.returncode == 0, result.stderr
    target = 'cache/writer-brief/task-preview/0001.md'
    assert f'<WF_VAR>short_context_file:{target}</WF_VAR>' in result.stdout
    assert '<WF_VAR>single_writer_context:{{short_context_file}}</WF_VAR>' in result.stdout
    brief = (tmp_path / target).read_text(encoding='utf-8')
    assert all(item in brief for item in ('两人仍被困', '未透露姓名', '措辞具体'))
    assert 'FUTURE_SECRET' not in brief


def test_workflow_consumes_context_without_overwriting_it():
    mvp = json.loads((ROOT / 'workflows/mvp/definition.json').read_text(encoding='utf-8'))
    context = next(n for n in mvp['nodes'] if n['id'] == 'script_smart_context')
    variable = next(v for v in mvp['variables'] if v['key'] == 'learning_context')
    assert variable['default'] == 'learning/context/mvp.md'
    assert context['node_params']['script_name'] == 'reference_distill'
    assert shlex.split(context['node_params']['script_args']) == [
        'prepare-context', '--scope', 'mvp', '--chapter', '{{chapter_number}}',
        '--draft-mode', '{{chapter_draft_mode}}',
    ]
    assert not context['save_output_to_file']
    for workflow in ['mvp', 'reference-distillation']:
        definition = json.loads((ROOT / f'workflows/{workflow}/definition.json').read_text(encoding='utf-8'))
        for node in definition['nodes']:
            if node.get('node_params', {}).get('script_name') == 'reference_intelligence_helper':
                assert not node['fail_auto_skip']


def test_existing_monitor_runs_against_actual_source_text(tmp_path):
    (tmp_path / 'learning/sources').mkdir(parents=True)
    (tmp_path / 'story/0001').mkdir(parents=True)
    excerpt = 'The character stopped in the doorway and chose to leave the letter unread. ' * 5
    (tmp_path / 'learning/sources/source.txt').write_text(excerpt, encoding='utf-8')
    (tmp_path / 'story/0001/chapter.md').write_text(excerpt, encoding='utf-8')
    result = run(tmp_path, 'check-similarity', '--chapter', '0001')
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report['status'] == 'checked'
    assert report['originality_report']['total_warnings'] > 0


def test_lexical_warnings_match_exhaustive_windows_including_ties_and_boundaries(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from reference_intelligence.originality_monitor import OriginalityMonitor

    def exhaustive(draft, reference):
        width = min(50, len(draft), len(reference))
        best = 0
        winner = ''
        for i in range(len(draft) - width + 1):
            for j in range(len(reference) - width + 1):
                segment = reference[j:j+width]
                score = sum(a == b for a, b in zip(draft[i:i+width], segment))
                if score > best:
                    best, winner = score, segment
        return best / width, winner

    rng = random.Random(123)
    long = ''.join(rng.choice('快乐世界😀xyz') for _ in range(62))
    references = [long, 'z' * 50, 'aXcZbcd', 'aXcZbcd']
    drafts = [long[12:], 'zz', 'abcd', '春', 'z' * 7 + 'a' * 43,
              ''.join('春' if i % 4 == 0 else c for i, c in enumerate(long[:50]))]
    monitor = OriginalityMonitor(lambda _: {'candidates': [
        {'evidence': {'raw_text': s}} for s in references]})
    for threshold in (0, 0.14, 0.5, 0.74, 0.75, 1):
        report = monitor.check_full_chapter('\n\n'.join(drafts), threshold)
        expected = [[result for ref in references if (result := exhaustive(draft, ref))[0] >= threshold]
                    for draft in drafts]
        actual = [(w['similarity_score'], w['similar_segment']) for w in report['warnings']]
        assert actual == [(score, segment + '...') for group in expected for score, segment in group]
        assert [p['max_similarity'] for p in report['paragraph_scores']] == [
            max((score for score, _ in group), default=0) for group in expected]
