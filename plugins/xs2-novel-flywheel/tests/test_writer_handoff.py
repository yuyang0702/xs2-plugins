"""Distinguish the writer's scene material from planning and audit records."""
import asyncio
import json

from test_character_center import book, service  # noqa: F401
from test_multi_scene import PLUGIN


def _workflow():
    return json.loads((PLUGIN / 'resources/workflows/mvp/definition.json').read_text(encoding='utf-8'))


def test_writing_context_is_scoped_to_body_writers():
    nodes = {n['id']: n for n in _workflow()['nodes']}
    assert {key for key, node in nodes.items() if node.get('node_params', {}).get('novel_writer_context')} == {
        'agent_sw', 'agent_aw', 'agent_dw', 'agent_iw', 'agent_dsw', 'agent_tw', 'agent_si'}
    assert nodes['rehearse_agent_sw']['node_params']['project_full_writer'] is True


def test_full_writer_reads_the_scene_not_audit_notes_or_an_old_rehearsal(book, service):
    directory = book / 'cache/multi/task-full'
    directory.mkdir(parents=True)
    (book / 'meta/character_voice_adaptations.md').write_text(
        '## 已采用\n### 阿杏\n熟人面前先问顾虑。\n### 外人\n无关的适配\n', encoding='utf-8')
    scene = {'id': 1, 'entry': '掌柜举着灯', 'turn': '阿杏指给他看账上的缺口。',
             'exit': '掌柜收起灯', 'knowledge': '掌柜还不知道是谁。',
             'rehearsal_cast': ['阿杏', '掌柜'], 'weight': 80, 'budget_reason': '篇幅按权重分配',
             'motivation_check': {'choices': [{'actor': '阿杏', 'current_goal': '保住作坊', 'trigger': '看见账本',
                                               'choice': '指出缺口', 'evidence': '核对用证据', 'basis': 'inferred'}]}}
    plan = {'focus': '阿杏在讲', 'plan_reason': '分场依据', 'scenes': [scene], 'continuity': {
        'facts': [{'value': '灯是借的', 'required': True, 'match_mode': 'any', 'source_quote': '原始凭据'}],
        'events': [{'id': 'e1', 'scene': 1, 'description': '申时前指出差额', 'expected_state': 'acted',
                    'after': [], 'source_quote': '原始凭据'}],
        'resource_ledgers': [{'id': '布', 'units': {'尺': 1}, 'accounts': [
            {'id': '旧账', 'opening': 75, 'opening_quote': '原始凭据'}],
            'transfers': [{'amount': 20, 'balance': 55, 'source_quote': '原始凭据'}]}]}}
    plan_path = directory / 'plan.json'
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    settings = {v['key']: v.get('default', '') for v in _workflow()['variables']}
    replies = {
        'director': {'public_start': '掌柜举着灯', 'roles': [
            {'name': '阿杏', 'knowledge': '灯是借的', 'goal': '保住作坊', 'voice': '直说'},
            {'name': '掌柜', 'knowledge': '天色晚了', 'goal': '查明细账', 'voice': '慢一些'}]},
        'opening-review': {'voice_or_knowledge': []},
        'actor-1': {'speech': '这儿。', 'action': '压着账页', 'private_beat': '绝不说出口', 'wants_reply': True},
        'actor-2': {'speech': '你松开点。', 'action': '', 'private_beat': '', 'wants_reply': False},
        'review': {'question_pileup': [], 'unsupported_commitment': [], 'voice_or_knowledge': []},
    }

    async def call(step, system, packet, parse):
        return parse(json.dumps(replies[step], ensure_ascii=False))

    def prepare():
        return asyncio.run(service.prepare_rehearsal(
            book, 'task-full', 'agent_sw', '0003', directory, 0, '', call,
            model_identity='mock', full_writer_context=settings))

    path, count, context = prepare()
    assert count == 1
    assert '{{pp_character_voice_file}}' not in context and '{{character_voice_adaptations_file}}' not in context
    assert '{{story_writer_context}}' in context and '{{book_contract_file}}' in context
    brief = (book / path).read_text(encoding='utf-8')
    assert json.loads(plan_path.read_text(encoding='utf-8')) == plan
    for required in ('阿杏在讲', '看见账本', '指出缺口', '掌柜还不知道是谁。', '灯是借的', '申时前指出差额',
                     '75', '20', '55', '熟人面前先问顾虑。', '会问清顾虑。', '旧识', '说得慢。', '你松开点。'):
        assert required in brief
    for dropped in ('分场依据', '原始凭据', '核对用证据', '篇幅按权重分配', '无关的适配', '绝不说出口', 'match_mode'):
        assert dropped not in brief

    # A new scene with no trial cannot inherit an exchange from the previous run.
    scene['rehearsal_cast'] = []
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    path, count, context = prepare()
    assert count == 0
    brief = (book / path).read_text(encoding='utf-8')
    assert '熟人面前先问顾虑。' in brief
    assert '你松开点。' not in brief and '会问清顾虑。' not in brief and '说得慢。' not in brief
    assert (directory / 'r-agent_sw.md').read_text(encoding='utf-8') == ''
    settings.update(character_voice_file='meta/custom.md', character_voice_adaptations_file='meta/other.md')
    assert prepare()[2] == settings['single_writer_context']


def test_unmatched_names_keep_the_original_sources(book, service):
    directory = book / 'cache/multi/unmatched'
    directory.mkdir(parents=True)
    plan = {'scenes': [{'id': 1, 'entry': '掌柜出门', 'turn': '遇见故人', 'rehearsal_cast': ['掌柜', '同名']}]}
    (directory / 'plan.json').write_text(json.dumps(plan), encoding='utf-8')
    settings = {v['key']: v.get('default', '') for v in _workflow()['variables']}
    path, count, context = asyncio.run(service.prepare_rehearsal(
        book, 'unmatched', 'agent_sw', '0004', directory, 0, '', None,
        model_identity='mock', full_writer_context=settings))
    assert count == 0 and context == settings['single_writer_context']
    assert '同名' not in (book / path).read_text(encoding='utf-8')
