import hashlib
import importlib.util
import json
import subprocess
import sys

from test_book_contract import PLUGIN, put
from test_chapter_reference_selection import NEAR_OUTLINE, REFERENCES, render
from test_multi_scene import module as multi_scene
from test_story_support import support


def adopt_rhythms(root):
    refs = support.references()
    put(root, '.novel-project.json', {'mode': 'long', 'values': {'conflict_plan_mode': 'serial_chapter'}})
    put(root, 'planning/writer_preferences.json', {})
    source_text = '朱砂印泥摔碎在长廊尽头。'
    source = {'text_sha256': hashlib.sha256(source_text.encode()).hexdigest()}
    put(root, 'learning/sources/source.txt', source_text)
    rows = []
    for key, feeling, scene, payoff, avoid in [
        ('recover', '释然', '关系和解', '让一个一直回避的请求得到回应', '竞速'),
        ('risk', '惊险', '追逐', '让先前押下的筹码换到片刻喘息', '和解'),
        ('unadopted', '释然', '重逢', '第三个候选专用兑现', '追逐'),
    ]:
        rows.append({'candidate_id': key, 'dimension': 'pacing', 'layer': 'structure',
                     'scopes': ['outline', 'mvp'], 'application_scope': ['general'],
                     'mechanism': '场面节奏', 'transfer_guidance': '根据角色已有的选择调整节拍。',
                     'constraints': [], 'evidence': [{'source_start': 0, 'source_end': len(source_text),
                                                      'excerpt': source_text, 'chapter_id': '0001'}],
                     'rhythm_pattern': {'target_emotion': feeling, 'use_when': scene, 'avoid_when': avoid,
                                        'reader_expectation': '等待一次回应', 'build': '延迟揭开结果',
                                        'payoff': payoff, 'next_hook': '停在选择的余味'}})
        pattern = rows[-1]['rhythm_pattern']
        rows[-1]['transfer_guidance'] = '；'.join(pattern[k] for k in ('reader_expectation', 'build', 'payoff', 'next_hook'))
        rows[-1]['constraints'] = [scene, avoid]
    digest = refs.fingerprint(rows)
    put(root, 'learning/candidates.json', {'source': source, 'candidates': rows, 'candidates_sha256': digest})
    selection = {'selected_candidate_ids': ['recover', 'risk'], 'candidates_sha256': digest}
    subprocess.run([sys.executable, str(REFERENCES), 'adopt', '--selection-json', json.dumps(selection)],
                   cwd=root, check=True)
    return refs, rows


def test_plan_and_writer_deliver_only_this_chapters_adopted_rhythm(tmp_path, monkeypatch):
    refs, rows = adopt_rhythms(tmp_path)
    monkeypatch.setenv('TASK_ID', 'rhythm-fixture')
    options = refs.planner_options(tmp_path, '关系和解', '0001')
    assert {row['id']: row.get('rhythm_pattern') for row in options['options']} == {
        'recover': rows[0]['rhythm_pattern'], 'risk': rows[1]['rhythm_pattern']}
    assert '朱砂印泥' not in json.dumps(options, ensure_ascii=False)
    put(tmp_path, 'cache/story-support/reference-options.json', options)
    put(tmp_path, 'near.json', {'volume_number': 1, 'is_new_volume': True, 'chapters': [
        {'number': 1, 'title': '重逢', 'summary': '试着和解', 'reference_ids': ['recover']},
        {'number': 2, 'title': '桥头', 'summary': '一次追逐', 'reference_ids': []}]})
    subprocess.run([sys.executable, str(NEAR_OUTLINE), '--input', 'near.json'], cwd=tmp_path, check=True)
    library = PLUGIN/'resources/script-library/xs2/production_guard/production_guard.py'
    spec = importlib.util.spec_from_file_location('rhythm_delivery', library)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    for chapter, selected in [('0001', ['recover']), ('0002', [])]:
        context = render(tmp_path, chapter, 'mvp')
        scene_plan = multi_scene().planning_sources(tmp_path, chapter, advisory=True)
        for text in (context, scene_plan):
            assert text.count('兑现：让一个一直回避的请求得到回应') == int(bool(selected))
            assert all(value not in text for value in ('朱砂印泥', '第三个候选专用兑现', '筹码换到片刻喘息'))
        assert context.count('让一个一直回避的请求得到回应') == int(bool(selected))
        receipt = support.load(tmp_path, 'learning/receipts/mvp.json')
        assert receipt['selection_source'] == 'outline' and receipt['reference_ids'] == selected
        assert [r['candidate_id'] for r in receipt['rhythm_references']] == selected
        if selected:
            row = receipt['rhythm_references'][0]
            assert row['target_emotion'] == '释然' and row['use_when'] == '关系和解'
            assert row['source_sha256'] == refs.active_blueprint(tmp_path)[1]['source']['text_sha256']
            assert row['evidence'] == [{'source_start': 0, 'source_end': 12, 'chapter_id': '0001'}]
            put(tmp_path, f'story/{chapter}/chapter.md', '两个人合力挪开旧箱子。')
            guard.record_reference_delivery(tmp_path, 'mvp', chapter, 'rhythm-fixture',
                                            {'node_states': {'agent_sw': {'status': 'completed'}}})
            delivery = support.load(tmp_path, f'learning/receipts/chapters/{chapter}/mvp.json')
            assert delivery['rhythm_references'] == receipt['rhythm_references']


def test_historical_plan_matches_its_target_emotion_and_respects_explicit_omission(tmp_path):
    refs, _ = adopt_rhythms(tmp_path)
    blueprint = refs.active_blueprint(tmp_path)[1]
    for chapter, target, selected in [('0001', '释然', ['recover']), ('0002', '惊险', ['risk']),
                                       ('0003', '陌生', [])]:
        put(tmp_path, f'planning/chapters/{chapter}.json', {'goal': '来到桥边', 'target_emotion': target})
        assert refs.chapter_selection(tmp_path, chapter, blueprint) == (selected, 'scene_match')
        render(tmp_path, chapter, 'mvp')
        brief = (tmp_path/f'cache/writer-brief/preview/{chapter}.md').read_text(encoding='utf8')
        assert ('让一个一直回避的请求得到回应' in brief) == ('recover' in selected)
        assert ('筹码换到片刻喘息' in brief) == ('risk' in selected)
    put(tmp_path, 'planning/chapters/0001.json', {'goal': '关系和解', 'reference_ids': []})
    assert refs.chapter_selection(tmp_path, '0001', blueprint) == ([], 'chapter_plan')
    # The author may later adopt a plot through the director, which writes a
    # chapter goal without changing the saved reference choice in the outline.
    put(tmp_path, 'cache/no/near_term.json', {'reference_selections': {'0002': {'reference_ids': []}}})
    assert refs.chapter_selection(tmp_path, '0002', blueprint) == ([], 'outline')


def test_writer_delivery_binds_this_tasks_handoff_even_with_an_older_published_body(tmp_path, monkeypatch):
    adopt_rhythms(tmp_path)
    monkeypatch.setenv('TASK_ID', 'writer-rhythm')
    put(tmp_path, 'planning/chapters/0001.json', {'goal': '重逢', 'reference_ids': ['recover']})
    render(tmp_path, '0001', 'mvp')
    put(tmp_path, 'story/0001/chapter.md', '这是之前发表的另一个版本。')
    draft = 'cache/chapter-handoff/0001/writer-rhythm/writer.md'
    put(tmp_path, draft, '她终于把欠下的谢意说出口。')
    library = PLUGIN/'resources/script-library/xs2/production_guard/production_guard.py'
    spec = importlib.util.spec_from_file_location('handoff_reference_delivery', library)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    native = {'snapshot_definition': {'nodes': [{'id': 'script_production_start',
                                                 'node_params': {'script_argv': ['--chapter-handoff']}}]},
              'node_states': {'agent_sw': {'status': 'completed'}}}
    guard.record_reference_delivery(tmp_path, 'mvp', '0001', 'writer-rhythm', native)
    receipt = support.load(tmp_path, 'learning/receipts/chapters/0001/mvp.json')
    assert receipt['body_sha256'] == hashlib.sha256((tmp_path/draft).read_bytes()).hexdigest()
    assert receipt['rhythm_references'][0]['candidate_id'] == 'recover'
