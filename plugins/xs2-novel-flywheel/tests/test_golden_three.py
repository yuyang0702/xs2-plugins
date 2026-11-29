import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
CLI = PLUGIN / 'resources/script-library/xs2/reader_review/reader_review.py'
NUMBERS = ('0001', '0002', '0003')
PROSE = (
    ('阿真记起父亲留下的旧柜。', '锁孔里露出半张船票。', '她决定上船找失踪的父亲。'),
    ('阿真拿着船票上了船。', '查票员从名册里撕去一页。', '她把纸角藏好，去找船医。'),
    ('船医接过她藏下的纸角。', '紫色药迹显出父亲的签字。', '她把纸角对着灯，又看到一行小字。'),
)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


@pytest.fixture
def book(tmp_path):
    write_json(tmp_path / '.novel-project.json', {'mode': 'serial'})
    for chapter, lines in zip(NUMBERS, PROSE):
        path = tmp_path / f'story/{chapter}/chapter.md'
        path.parent.mkdir(parents=True)
        path.write_text('\n\n'.join(lines), encoding='utf-8')
    return tmp_path


def run(book, action, *, chapter='0003', task='read-3', ok=True):
    proc = subprocess.run([sys.executable, str(CLI), 'golden-' + action, '--chapter', chapter],
                          cwd=book, capture_output=True, encoding='utf-8',
                          env={**os.environ, 'TASK_ID': task, 'PYTHONIOENCODING': 'utf-8'})
    assert (proc.returncode == 0) == ok, proc.stderr + proc.stdout
    return dict(re.findall(r'<WF_VAR>([^:]+):([^<]+)</WF_VAR>', proc.stdout)) if ok else proc.stderr


def verdict():
    chapters = []
    for chapter, lines in zip(NUMBERS, PROSE):
        chapters.append({'chapter': chapter,
                         **{dim: {'quote': lines[i], 'reading': lines[i] + '写出了当下的选择。'}
                            for dim, i in [('expectation', 0), ('build', 1), ('payoff', 1), ('next_hook', 2)]},
                         'status': 'pass', 'revision': ''})
    transitions = [
        {'from': '0001', 'to': '0002', 'promise_quote': PROSE[0][-1], 'response_quote': PROSE[1][0],
         'status': 'paid', 'reading': '寻父的决定带来登船行动。', 'revision': ''},
        {'from': '0002', 'to': '0003', 'promise_quote': PROSE[1][-1], 'response_quote': PROSE[2][0],
         'status': 'deferred', 'reading': '船医接过纸角，真相暂缓，眼前行动已承接。', 'revision': ''}]
    return {'chapters': chapters, 'transitions': transitions}


def test_full_prose_report_is_required_and_reused_only_for_same_three_bodies(book):
    out = run(book, 'prepare')
    assert out['golden_mode'] == 'read'
    text = (book / out['golden_input']).read_text(encoding='utf-8')
    for lines in PROSE:
        assert all(line in text for line in lines)
    write_json(book / out['golden_raw_path'], verdict())
    run(book, 'commit')
    run(book, 'gate')
    report = json.loads((book / 'quality/golden-three.json').read_bytes())
    assert report['verdict'] == 'pass'
    link = report['transitions'][0]
    assert link['promise_anchor']['line'] == 5 and link['response_anchor']['chapter'] == '0002'
    assert len(report['sources']) == 3
    assert run(book, 'prepare', chapter='0001', task='read-1')['golden_mode'] == 'reuse'
    path = book / 'story/0002/chapter.md'
    path.write_text(path.read_text(encoding='utf-8') + '\n她把船票翻了过来。', encoding='utf-8')
    assert '连读' in run(book, 'gate', ok=False)
    assert run(book, 'prepare', chapter='0002', task='rewrite-2')['golden_mode'] == 'read'


@pytest.mark.parametrize('fault', ['wrong_chapter_quote', 'missing_link', 'missing_dimension', 'no_fix'])
def test_rejects_ungrounded_incomplete_or_unactionable_review(book, fault):
    out = run(book, 'prepare')
    raw = verdict()
    if fault == 'wrong_chapter_quote':
        raw['transitions'][0]['response_quote'] = PROSE[2][1]
    elif fault == 'missing_link':
        raw['transitions'].pop()
    elif fault == 'missing_dimension':
        del raw['chapters'][0]['build']
    else:
        raw['transitions'][1]['status'] = 'broken'
    write_json(book / out['golden_raw_path'], raw)
    assert '连读' in run(book, 'commit', ok=False)
    assert not (book / 'quality/golden-three.json').exists()


def test_material_break_persists_actionable_report_and_blocks(book):
    out = run(book, 'prepare')
    raw = verdict()
    raw['transitions'][0].update(status='broken', reading='她上船后再没有寻父的动作。',
                                 revision='让她先向查票员打听父亲，问话引出名册。')
    write_json(book / out['golden_raw_path'], raw)
    run(book, 'commit')
    assert '问话引出名册' in run(book, 'gate', ok=False)
    report = json.loads((book / 'quality/golden-three.json').read_bytes())
    assert report['verdict'] == 'revise'


def test_pending_polished_first_chapter_replaces_old_formal_text_in_read(book):
    folder = book / 'cache/chapter-handoff/0001/new-polish'
    write_json(folder / 'input.json', {'chapter': '0001'})
    revised = '阿真把船票还给了查票员。'
    (folder / 'chapter.md').write_text(revised, encoding='utf-8')
    out = run(book, 'prepare', chapter='0001', task='new-polish')
    text = (book / out['golden_input']).read_text(encoding='utf-8')
    assert revised in text and PROSE[0][0] not in text
    (book / 'story/0002/chapter.md').write_text('他在码头等了一夜。', encoding='utf-8')
    write_json(book / out['golden_raw_path'], verdict())
    assert '变化' in run(book, 'commit', chapter='0001', task='new-polish', ok=False)


def test_short_book_and_unfinished_opening_skip_paid_read(book):
    (book / 'story/0003/chapter.md').unlink()
    assert run(book, 'prepare', chapter='0002')['golden_mode'] == 'skip'
    run(book, 'gate', chapter='0002')
    write_json(book / '.novel-project.json', {'mode': 'short'})
    assert run(book, 'prepare', task='short')['golden_mode'] == 'skip'


@pytest.mark.parametrize('stage', ['polish', 'reader-sim', 'post-hoc'])
def test_normal_graph_has_no_route_from_start_to_finish_around_golden_gate(stage):
    graph = json.loads((PLUGIN / f'resources/workflows/{stage}/definition.json').read_bytes())
    start, end = 'script_production_start', 'script_production_finish'
    def reachable(blocked):
        pending, seen = [start], set()
        while pending:
            node = pending.pop()
            if node in seen or node in blocked:
                continue
            seen.add(node)
            pending.extend(e['target'] for e in graph['edges'] if e['source'] == node)
        return seen
    assert 'agent_golden_three_reader' in reachable(set())
    assert end in reachable(set()) and end not in reachable({'script_golden_gate'})


def test_explicit_serial_scope_wins_over_inherited_short_workflow_default(book):
    write_json(book / '.novel-project.json', {'mode': 'serial', 'values': {'conflict_plan_mode': 'short_full'}})
    assert run(book, 'prepare')['golden_mode'] == 'read'


def test_native_finish_rechecks_all_chapters_inside_publication_lease(book):
    from test_production_preflight import module
    guard = module()
    out = run(book, 'prepare')
    write_json(book / out['golden_raw_path'], verdict())
    run(book, 'commit')
    run(book, 'gate')
    (book / 'story/0001/chapter.md').write_text('改过的船票去了别处。', encoding='utf-8')
    lease = guard.claim(book, 'book/manuscript', 'wf/read-3', {'snapshot': 'book'})
    saved = {'manifest': {'chapter': '0003', 'task_id': 'read-3', 'workflow_id': 'wf', 'stage': 'polish'}, 'lease': lease}
    native = {'snapshot_definition': {'nodes': [{'id': 'script_golden_gate'}]},
              'node_states': {'script_golden_gate': {'status': 'completed'}}}
    with pytest.raises(ValueError, match='连读'):
        guard._finish(book, saved, native)


def test_short_book_partial_scheme_retains_its_existing_finish_behavior(book):
    from test_production_preflight import module
    write_json(book / '.novel-project.json', {'mode': 'short'})
    guard = module()
    lease = guard.claim(book, 'book/manuscript', 'wf/short-check', {'snapshot': 'short'})
    saved = {'manifest': {'chapter': '0001', 'task_id': 'short-check', 'workflow_id': 'wf', 'stage': 'polish'}, 'lease': lease}
    native = {'snapshot_definition': {'nodes': [{'id': 'script_golden_gate'}]}, 'node_states': {}}
    guard._finish(book, saved, native)


@pytest.mark.parametrize('stage', ['polish', 'reader-sim', 'post-hoc'])
def test_host_executes_golden_gate_after_either_conditional_branch(stage):
    from src.workflow.definition import WorkflowDef
    graph = WorkflowDef.from_dict(json.loads((PLUGIN / f'resources/workflows/{stage}/definition.json').read_bytes()))
    step = graph.get_execution_plan(start_node_id='gw_golden_three')[0]
    node_ids = {node.id for node in graph.nodes}
    assert step['convergence_node_id'] == 'script_golden_gate'
    for branch in step['branches']:
        skipped = graph._collect_branch_nodes(graph.edges, node_ids, branch['target'], step['convergence_node_id'])
        assert 'script_golden_gate' not in skipped
