import json

import pytest

from test_local_revision import module as local_revision
from test_reader_review_p0 import book, review, write
from test_reader_v24 import PLUGIN, branches, fact_v2


BODY = '林川伸手按住门。\n\n他的手仍旧按在门板上。\n\n门后的脚步停了。'
TARGET = '他的手仍旧按在门板上。'
ASSESSMENT = '读者正在等门后的人作何反应，第二段再次交代了手的位置。'


def setup_chapter(root, *, pacing=True, unrestricted=False):
    book(root)
    if unrestricted:
        write(root, '.novel-project.json', {'mode': 'short', 'values': {}})
    write(root, 'story/0004/chapter.md', BODY)
    write(root, 'cache/story-support/context.md', '当事人只知道门后有脚步。')
    m = review()
    out = m.prepare(root, '0004', 'pacing-test', parallel=True, protocol=2, pacing_review=pacing)
    m.freeze_parallel(root, out['reader_review_binding'], out['reader_review_binding_sha'])
    return m, out


def blind_report(issues=()):
    return {'summary': '门后的反应明确。', 'decisions': [], 'issues': list(issues),
            'coverage': {'first_exchange': [], 'key_turn': ['p0003']}}


def test_default_polish_requires_pacing_review_for_the_current_chapter():
    wf = json.loads((PLUGIN / 'resources/workflows/polish/definition.json').read_bytes())
    nodes = {n['id']: n for n in wf['nodes']}
    argv = nodes['script_reader_review_prepare']['node_params']['script_argv']
    assert argv[argv.index('--chapter') + 1] == '{{chapter_number}}'
    assert '--pacing-review' in argv
    schema = nodes['agent_blind_reader']['node_params']['json_output_schema']
    assert 'pacing_review' in schema['required']
    assert set(schema['properties']['pacing_review']['required']) == {'assessment', 'findings'}
    prompt = nodes['agent_blind_reader']['first_message'].split('<OUTPUT_SCHEMA>')[0]
    assert '拿掉这句，读者会失去什么' in prompt
    assert 'impact' in prompt.split('拿掉这句，读者会失去什么', 1)[1]


def test_blind_readers_and_local_critic_use_the_existing_evidence_contract():
    for workflow, roles in [('polish', ('agent_blind_reader', 'agent_sc')), ('reader-sim', ('agent_blind_reader',))]:
        wf = json.loads((PLUGIN / f'resources/workflows/{workflow}/definition.json').read_bytes())
        nodes = {n['id']: n for n in wf['nodes']}
        for role in roles:
            message, schema = nodes[role]['first_message'].split('<OUTPUT_SCHEMA>')
            for phrase in ('私心、顾虑或误判', '换个人讲', '这句对白', '解释了已经看懂的事',
                           '拿掉这处细节', '哪一句开始想跳读', '无需逐项作答', '允许保留原文'):
                assert phrase in message, (workflow, role, phrase)
            assert '原句和上下文' in message
            assert json.loads(schema.split('</OUTPUT_SCHEMA>')[0]) == nodes[role]['node_params']['json_output_schema']


@pytest.mark.parametrize('kind,unrestricted', [('repeated_description', True), ('delayed_progress', False)])
def test_fourth_chapter_publishes_located_pacing_advice_with_author_scope(tmp_path, kind, unrestricted):
    m, out = setup_chapter(tmp_path, unrestricted=unrestricted)
    issue = {'id': 'door', 'kind': 'expression', 'priority': 'low', 'actionability': 'targeted',
             'location': '第二段', 'excerpts': [TARGET, '林川伸手按住门。'],
             'scene_focus': {'quote': TARGET, 'preserve': ['林川伸手按住门。']},
             'impact': ASSESSMENT + '只去掉第二句仍能知道他按着门，脚步停下时的位置也清楚。',
             'goal': '合并交代手的位置，让脚步声自然接上。'}
    pacing = {'assessment': ASSESSMENT, 'findings': [{'kind': kind, 'issue_id': 'door'}]}
    raw = blind_report([issue]) | {'pacing_review': pacing}
    context = fact_v2()
    if unrestricted:
        context['revision_scope'] = {'mode': 'unrestricted', 'summary': '本章允许局部润色。', 'assessments': []}
    args = branches(tmp_path, m, out, raw, context)
    assert m.join(*args)['reader_reconcile_required'] == 'no'
    report = m.commit(*args)
    assert report['blind_review']['pacing_review'] == pacing
    assert report['issues'][0]['scene_focus'] == issue['scene_focus']
    assert report['issues'][0]['impact'] == issue['impact']
    source = {'source_body': BODY, 'source_sha256': report['body_sha256'],
              'reader_report': report, 'book_contract_sha256': report['book_contract_sha256']}
    ready = local_revision().confirmed_reader(tmp_path, '0004', source)
    if unrestricted:
        assert report['issues'][0]['editability'] == 'editable'
        assert [g['id'] for g in ready['goals']] == ['door']
    else:
        assert report['issues'][0]['editability'] != 'editable'
        assert ready is None
    assert (tmp_path / 'story/0004/chapter.md').read_text(encoding='utf8') == BODY


def test_clean_pacing_accepts_empty_findings_without_length_or_edit_requirements(tmp_path):
    m, out = setup_chapter(tmp_path)
    raw = blind_report() | {'pacing_review': {'assessment': '按住门后听脚步的短暂停顿保留视角人物的判断时间。',
                                              'findings': []}}
    args = branches(tmp_path, m, out, raw, fact_v2())
    m.join(*args)
    report = m.commit(*args)
    assert report['verdict'] == 'pass' and report['issues'] == []


@pytest.mark.parametrize('pacing', [None, {'assessment': ASSESSMENT, 'findings': [
    {'kind': 'repeated_description', 'issue_id': 'missing'}]}])
def test_missing_or_unlocated_pacing_report_retries_only_the_reviewer(tmp_path, pacing):
    m, out = setup_chapter(tmp_path)
    raw = blind_report()
    if pacing is not None:
        raw['pacing_review'] = pacing
    write(tmp_path, out['reader_blind_raw_path'], raw)
    with pytest.raises(m.InvalidReviewReport):
        m.commit_blind(tmp_path, out['reader_review_binding'], out['reader_review_binding_sha'])
    assert not (tmp_path / out['reader_blind_report']).exists()


def test_old_inflight_review_keeps_original_contract_on_retry(tmp_path):
    m, out = setup_chapter(tmp_path, pacing=False)
    assert m.prepare(tmp_path, '0004', 'pacing-test', parallel=True, protocol=2, pacing_review=True) == out
    write(tmp_path, out['reader_blind_raw_path'], blind_report())
    assert m.commit_blind(tmp_path, out['reader_review_binding'],
                          out['reader_review_binding_sha'])['reader_blind_report_sha']
