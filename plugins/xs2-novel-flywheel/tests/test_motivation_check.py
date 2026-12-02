import json
from importlib import import_module

import pytest

from test_character_center import service  # noqa: F401
from test_multi_scene import PLUGIN, module


def scene():
    return {'id': 1, 'entry': '门外的脚步声停住了。', 'turn': '掌柜把门闩插上。',
            'knowledge': '掌柜听见了脚步声。', 'exit': '门已闩上。', 'weight': 1,
            'budget_reason': '留出掌柜辨认来人的时间。', 'rehearsal_cast': []}


def decision():
    return {'actor': '掌柜', 'current_goal': '护住借宿的人', 'trigger': '陌生的脚步声停在门外',
            'choice': '插上门闩以挡住来人', 'basis': 'inferred', 'evidence': '脚步声停住了'}


def test_default_planner_checks_before_splitting_and_schema_matches_prompt():
    workflow = json.loads((PLUGIN / 'resources/workflows/mvp/definition.json').read_text(encoding='utf-8'))
    nodes = {node['id']: node for node in workflow['nodes']}
    def outgoing(key):
        return {edge['target'] for edge in workflow['edges'] if edge['source'] == key}

    assert outgoing('agent_nw') == {'script_multi_plan'}
    assert outgoing('script_multi_plan') == {'gw-mqdqscyd-0'}
    assert '--check-motives' in nodes['script_multi_plan']['node_params']['script_argv']
    planner = nodes['agent_nw']
    schema = planner['node_params']['json_output_schema']
    assert json.loads(planner['first_message'].split('<OUTPUT_SCHEMA>')[1].split('</OUTPUT_SCHEMA>')[0]) == schema
    assert 'motivation_check' in schema['properties']['scenes']['items']['required']
    for writer in ('agent_sw', 'agent_aw', 'agent_dw', 'agent_iw', 'agent_dsw', 'agent_tw', 'agent_si'):
        assert '人物动机' in nodes[writer]['first_message']


def test_failing_plan_returns_to_planner_before_writer_and_repaired_brief_reaches_both_paths(
        tmp_path, monkeypatch, capsys, service):
    m = module()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('TASK_ID', 'motive-test')
    directory = tmp_path / 'cache/multi/motive-test'
    arguments = ['--target', '300-330', '--pov', 'third_person']
    monkeypatch.setattr('sys.argv', ['multi_scene', 'prepare', *arguments])
    m.main()
    capsys.readouterr()
    row = scene()
    plan = {'focus': '掌柜', 'plan_reason': '留在门边的一场', 'scenes': [row]}
    m.save_json(directory / 'plan.json', plan)
    monkeypatch.setattr('sys.argv', ['multi_scene', 'plan', '--check-motives', *arguments])
    m.main()
    output = capsys.readouterr().out
    assert 'target="agent_nw"' in output and '第1场人物动机' in output
    assert not list(directory.glob('brief-*.json')) and not (directory / 'allocation.json').exists()
    choice = decision()
    row['motivation_check'] = {'choices': [choice], 'no_choice_reason': ''}
    m.save_json(directory / 'plan.json', plan)
    m.main()
    assert 'multi_plan_file' in capsys.readouterr().out
    m.main()  # Replaying this accepted plan leaves the same allocation and brief.
    assert 'multi_plan_file' in capsys.readouterr().out
    assert m.read_json(directory / 'brief-6.json')['motivation_check']['choices'] == [choice]
    rehearsal = import_module(service.__package__ + '.production_rehearsal')
    compact = rehearsal._writer_brief(m.read_json(directory / 'plan.json'), [], {})
    for field in ('actor', 'current_goal', 'trigger', 'choice'):
        assert choice[field] in compact


def test_passive_scene_and_numbered_existing_fact_need_no_new_event():
    m = module()
    observation = scene() | {'motivation_check': {'choices': [], 'no_choice_reason': '风把门吹开，众人听见落锁。'}}
    followup = scene() | {'id': 2, 'motivation_check': {'choices': [
        decision() | {'basis': 'documented', 'evidence': '@Q0002'},
        decision() | {'evidence': '门已闩上。'}], 'no_choice_reason': ''}}
    m.validate_motives([observation, followup], '既有前文\n掌柜答应过护住借宿的人。')


@pytest.mark.parametrize('evidence', [
    '@Q0001；@Q0003；@Q0004', '@Q0001, @Q0003、@Q0004', '@Q0001 @Q0004', '脚步声停住了。',
])
def test_documented_motive_accepts_frozen_references_or_one_contiguous_quote(evidence):
    row = scene() | {'motivation_check': {'choices': [
        decision() | {'basis': 'documented', 'evidence': evidence}], 'no_choice_reason': ''}}
    module().validate_motives([row], '客人已经抵店。\n\n脚步声停住了。\n风起了。')


@pytest.mark.parametrize('evidence', [
    '@Q0001；@Q0002', '@Q0001；@Q9999', '@Q0001；风起了。', '依据 @Q0001', '@Q0001，',
])
def test_documented_motive_rejects_the_entire_mixed_or_invalid_reference_list(evidence):
    row = scene() | {'motivation_check': {'choices': [
        decision() | {'basis': 'documented', 'evidence': evidence}], 'no_choice_reason': ''}}
    with pytest.raises(ValueError, match='第1场人物动机'):
        module().validate_motives([row], '脚步声停住了。\n\n风起了。\n资料中的例号 @Q9999 不是一条记录。')


@pytest.mark.parametrize('check', [
    {'choices': [], 'no_choice_reason': ''},
    {'choices': [decision() | {'current_goal': ' '}], 'no_choice_reason': ''},
    {'choices': [decision() | {'basis': 'documented', 'evidence': '@Q0999'}], 'no_choice_reason': ''},
    {'choices': [decision() | {'evidence': '邻班送来认人的画像。'}], 'no_choice_reason': ''},
])
def test_unjustified_or_future_only_choices_are_rejected(check):
    early = scene() | {'motivation_check': check}
    later = scene() | {'id': 2, 'entry': '邻班送来认人的画像。',
                       'motivation_check': {'choices': [], 'no_choice_reason': '画像在下一场才被看见。'}}
    with pytest.raises(ValueError, match='第1场人物动机'):
        module().validate_motives([early, later], '')
