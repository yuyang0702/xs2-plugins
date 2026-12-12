import copy
import json

import pytest

from test_reference_distill import PLUGIN_ROOT, run


BEATS = ('reader_expectation', 'build', 'payoff', 'next_hook')
PATTERN = dict(zip(BEATS, ('建立读者希望得到的明确答复', '连续排除两种便宜的解释',
                          '让角色以代价换来可以验证的答案', '答案使先前的承诺变得更难兑现')))
PATTERN.update(target_emotion='从不安转为短暂释然', use_when='角色必须作出不可撤回的判断',
               avoid_when='本场景承担休整功能或刚刚兑现过相同情绪')
ROWS = [
    ('雨夜无人应门。', '第三次敲门时，灯灭了。', '门闩终于在内侧响了一声。', '门缝里伸出的是一只小手。'),
    ('孩子手里有张车票。', '铁门旁的钟快了半刻。', '售票员认出了褪色的日期。', '那班车今晚仍然经过。'),
    ('月台上只有一盏灯。', '远方先传来两声短笛。', '车窗上亮出了约好的手势。', '对面车道也有人举手。'),
]


def read(root, path):
    return json.loads((root / path).read_text(encoding='utf-8'))


def write(root, path, data):
    (root / path).write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


def cli(root, *args):
    result = run(root, *args)
    assert result.returncode == 0, result.stderr
    return result.stdout


def start(root, mode='serial_chapters', numbers=(1, 2, 3, 4)):
    body = '序章\n引子里的事。\n' + ''.join(f'第{n}章 来信\n' + '\n'.join(
        ROWS[n - 1] if 1 <= n <= 3 else ['这是后来发生的事。']) + '\n' for n in numbers)
    (root / 'book.txt').write_text(body, encoding='utf-8')
    cli(root, 'split', '--input', 'book.txt', '--source-mode', mode)
    return body, read(root, 'learning/cache/windows.json')


def reply(packet, n):
    return {**{key: packet[key] for key in ('chapter_id', 'packet_sha256')},
            'beats': {key: {'status': 'observed', 'reading': label, 'excerpt': quote}
                      for key, quote, label in zip(BEATS, ROWS[n - 1],
                          ('读者期待主角得到回应。', '延迟答复让读者更加不安。', '信号使等待得到回应。', '意外回应引出新的问题。'))},
            'candidate': {'mechanism': '延迟答复后转换疑问', 'application_scope': 'general',
                          'rhythm_pattern': PATTERN}}


def validate(root, cid, data):
    write(root, f'learning/cache/opening/{cid}.reply.json', data)
    return cli(root, 'opening-validate', '--chapter-id', cid)


def test_opening_cli_chapter_evidence_reusable_candidates_and_profile(tmp_path):
    body, catalog = start(tmp_path)
    cli(tmp_path, 'opening-prepare')
    ids = [row['id'] for row in catalog['chapters'][1:4]]
    for n, cid in enumerate(ids, 1):
        packet = read(tmp_path, f'learning/cache/opening/{cid}.packet.json')
        assert packet['chapter_number'] == n and ROWS[n-1][-1] in str(packet['passages'])
        data = reply(packet, n)
        if n == 1:
            forged = copy.deepcopy(data)
            forged['beats']['payoff']['excerpt'] = ROWS[1][2]
            assert 'WF_REJECT_UPSTREAM' in validate(tmp_path, cid, forged)
            copied = copy.deepcopy(data)
            copied['candidate']['rhythm_pattern']['payoff'] = ROWS[0][2]
            assert 'WF_REJECT_UPSTREAM' in validate(tmp_path, cid, copied)
            missing = copy.deepcopy(data)
            del missing['beats']['build']
            assert 'WF_REJECT_UPSTREAM' in validate(tmp_path, cid, missing)
        if n == 3:
            data['beats']['next_hook'] = {'status': 'unobserved', 'reading': '此处没有足够证据判断下一章的问题。'}
            data['candidate'] = None
        assert 'WF_REJECT_UPSTREAM' not in validate(tmp_path, cid, data)
    assert 'opening_chapter_ids:[]' in cli(tmp_path, 'opening-prepare')
    for entry in catalog['windows']:
        write(tmp_path, 'learning/cache/raw.json', {'window_id': entry['window_id'],
              'source_sha256': catalog['source']['text_sha256'], 'candidates': []})
        cli(tmp_path, 'normalize', '--input', 'learning/cache/raw.json', '--window-id', entry['window_id'])
    cli(tmp_path, 'merge', '--require-opening')
    report = read(tmp_path, 'learning/dna/golden_opening.json')
    assert report['missing_chapters'] == [] and [r['chapter_number'] for r in report['chapters']] == [1, 2, 3]
    for chapter in report['chapters']:
        assert set(chapter['beats']) == set(BEATS)
        for beat in chapter['beats'].values():
            if beat['status'] == 'observed':
                proof = beat['evidence']
                assert body[proof['source_start']:proof['source_end']] == proof['excerpt']
    candidate, = read(tmp_path, 'learning/candidates.json')['candidates']
    assert candidate['rhythm_pattern'] == PATTERN
    assert set(candidate['scopes']) == {'mvp', 'outline'} and candidate['dimension'] == 'pacing'
    assert {proof['chapter_id'] for proof in candidate['evidence']} == set(ids[:2])
    assert report['chapters'][0]['candidate_id'] == candidate['candidate_id']
    assert report == read(tmp_path, 'learning/dna/summary-input.json')['golden_opening']
    from test_reference_distill import _load_module
    dna = _load_module().writing_dna
    write(tmp_path, 'learning/dna/summary.raw.json', {'source_sha256': catalog['source']['text_sha256'],
          'documents': {name: '只分析已导入的章节，原文允许检查角色回应造成的读者情绪变化。' * 3 for name in dna.DOCUMENTS}})
    cli(tmp_path, 'finalize-dna')
    assert read(tmp_path, 'learning/dna/profile.json')['golden_opening'] == report
    assert '黄金三章' in (tmp_path / 'learning/reference_profile.md').read_text(encoding='utf-8')


@pytest.mark.parametrize(('mode', 'numbers', 'expected'), [
    ('serial_chapters', (2, 9, 10), [2]), ('serial_full', (1, 2, 3, 4), [1, 2, 3]),
    ('short_full', (1, 2, 3), []), ('serial_chapters', (72, 73, 74), [])])
def test_golden_opening_selects_true_original_chapters(tmp_path, mode, numbers, expected):
    start(tmp_path, mode, numbers)
    cli(tmp_path, 'opening-prepare')
    paths = (tmp_path / 'learning/cache/opening').glob('*.packet.json')
    assert sorted(read(tmp_path, p)['chapter_number'] for p in paths) == expected


def test_reference_distillation_runs_opening_reader_before_merging():
    flow = json.loads((PLUGIN_ROOT / 'resources/workflows/reference-distillation/definition.json').read_text(encoding='utf8'))
    nodes = {node['id']: node for node in flow['nodes']}
    assert 'agent_golden_opening' in nodes
    agent = nodes['agent_golden_opening']
    assert agent['agent_type'] == 'xs2-reference-distiller' and agent['save_output_to_file']
    edges = {(edge['source'], edge['target']) for edge in flow['edges']}
    route = ['gw_window_loop', 'script_opening_prepare', 'gw_opening_loop', 'agent_golden_opening',
             'script_opening_validate', 'gw_opening_loop', 'script_merge_candidates']
    assert set(zip(route, route[1:])) <= edges
    assert '--require-opening' in nodes['script_merge_candidates']['node_params']['script_argv']


def test_selected_library_opening_reaches_chapter_context_without_an_adopted_plan(tmp_path):
    (tmp_path / 'learning').mkdir()
    write(tmp_path, '.novel-project.json', {'mode': 'serial'})
    row = {'candidate_id': 'pace-a', 'source_sha256': 'a' * 64, 'rhythm_pattern': PATTERN}
    write(tmp_path, 'learning/candidates.json', {'library_openings': {'first': {'0001': row}}})
    for library, chapter, expected in [('first', '0001', True), ('first', '0002', False),
                                        ('first', '0004', False), ('second', '0001', False)]:
        write(tmp_path, 'learning/library_refs.json', {'items': ['first', 'second'], 'active_library_id': library})
        cli(tmp_path, 'prepare-context', '--scope', 'mvp', '--chapter', chapter)
        context = (tmp_path / 'learning/context/mvp.md').read_text(encoding='utf-8')
        assert (PATTERN['reader_expectation'] in context) == expected
        receipt = read(tmp_path, 'learning/receipts/mvp.json')
        assert bool(receipt.get('library_opening')) == expected
    write(tmp_path, 'learning/library_refs.json', {'items': ['first', 'second'], 'active_library_id': 'second',
                                                   'opening_library_id': 'first'})
    cli(tmp_path, 'prepare-context', '--scope', 'polish', '--chapter', '0001')
    assert read(tmp_path, 'learning/receipts/polish.json')['library_opening']['library_id'] == 'first'


def test_writer_borrows_once_at_the_scale_of_the_adopted_chapter(tmp_path, monkeypatch):
    from test_chapter_rhythm_reference import adopt_rhythms

    _, rows = adopt_rhythms(tmp_path)
    monkeypatch.setenv('TASK_ID', 'planned-opening')
    pattern = rows[0]['rhythm_pattern']
    row = {'candidate_id': 'recover', 'rhythm_pattern': pattern}
    candidates = read(tmp_path, 'learning/candidates.json')
    candidates['library_openings'] = {'book': {'0001': row}}
    write(tmp_path, 'learning/candidates.json', candidates)
    write(tmp_path, '.novel-project.json', {'mode': 'serial'})
    write(tmp_path, 'learning/library_refs.json', {'items': ['book'], 'active_library_id': 'book'})
    labels = {'next_hook': '余波或后续期待', 'payoff': '兑现', 'reader_expectation': '读者期待',
              'build': '蓄势', 'target_emotion': '目标情绪', 'use_when': '适用场面', 'avoid_when': '不宜采用的场面'}
    prefix = '本章专用的已核验开篇参考（recover），按本章所需选用：'
    copy = prefix + '\n'.join(f'{label}：{pattern[key]}' for key, label in labels.items())
    adapted = prefix + '读者期待：小满会把话问出口吗？'
    intent = '让两人吃完饭再问起借车的事。'
    write(tmp_path, 'planning/writer_preferences.json', {'chapters': {'0001': [copy, adapted, intent]}})
    (tmp_path / 'planning/chapters').mkdir(parents=True, exist_ok=True)
    for selected in ([], ['recover']):
        write(tmp_path, 'planning/chapters/0001.json', {'goal': '在桥头一起吃午饭。', 'intent': intent,
                                                      'reference_ids': selected})
        cli(tmp_path, 'prepare-context', '--scope', 'mvp', '--chapter', '0001')
        brief = (tmp_path / 'cache/writer-brief/planned-opening/0001.md').read_text(encoding='utf8')
        context = (tmp_path / 'learning/context/mvp.md').read_text(encoding='utf8')
        for text in (brief, context):
            assert text.count(pattern['reader_expectation']) == 1
            assert text.count(pattern['payoff']) == int(bool(selected))
        assert brief.count(intent) == 1 and adapted in brief
