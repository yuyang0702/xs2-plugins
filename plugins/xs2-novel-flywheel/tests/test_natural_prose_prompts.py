"""Regression contracts for the prompts that actually reach novel writers."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re

import pytest


ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "resources"
PROSE_AGENTS = (
    "novel-writer", "novel-single-writer", "novel-dialogue-writer",
    "novel-action-writer", "novel-internal-writer", "novel-description-writer",
    "novel-storyboard-integrator", "novel-transition-writer",
    "novel-polisher", "novel-professional-polisher",
    "novel-multi-scene-planner", "novel-multi-scene-writer",
    "xs2-local-revision-writer",
)
# These are obsolete imperatives, not banned words in the novel itself.
# Fact, schema, information-access and author-specified constraints are retained.
MECHANICAL = re.compile(
    r"永远执行|长短句交替|禁止(?:使用)?破折号|禁止被动语态|禁止省略主谓语"
    r"|禁止情绪副词|禁止对偶排比|禁止悖论句|感知必须有(?:后果|即刻)"
    r"|(?<!不是)(?:每句|每段|每轮对话|每槽|每次内心活动|每千字|每三千字|每\s*200\s*字)[^\n]{0,35}(?:≤|不超过|至少|必须)"
    r"|连续三(?:句|段)[^\n]{0,45}(?:打碎|打散|切开|合并)"
    r"|超过\s*5\s*句[^\n]{0,15}必须拆"
    r"|最多\s*\d+\s*字/处|\d+-\d+句，至少.{0,5}感官|一句一个感官细节"
    r"|情绪不命名|连续\s*150\s*字[^\n]{0,20}插"
    r"|日常场景\s*\d+-\d+\s*句|不超过\s*1\s*句|60-200\s*字"
    r"|每个场景至少.{0,8}感官|每个段落里至少|哪怕配角也得有一个小动作"
    r"|不写「他心想」「他意识到」|第一个偏即时反应（短）"
)


def test_quota_audit_distinguishes_a_ban_from_an_instruction_rejecting_quotas():
    assert MECHANICAL.search("每段必须增加一个动作。")
    assert not MECHANICAL.search("写法不是每段必须执行的清单。")


def test_single_writer_only_receives_each_static_paragraph_once(prompt_manager):
    prompt = prompt_manager.get_prompt_text('novel-single-writer')
    paragraphs = [part.strip() for part in prompt.split('\n\n') if len(part.strip()) >= 80]
    assert len(paragraphs) == len(set(paragraphs))


def test_scene_writer_does_not_override_the_books_narration_scope():
    workflow = json.loads((RESOURCES / 'workflows/mvp/definition.json').read_text(encoding='utf8'))
    scenes = [node for node in workflow['nodes'] if node.get('agent_type') == 'novel-multi-scene-writer'
              and '{{multi_brief_' in node.get('first_message', '')]
    assert len(scenes) == 6
    for node in scenes:
        message = node['first_message']
        assert '{{book_contract_file}}' in message
        assert '只写既定焦点人物所见' not in message
        assert '不叙述旁人内心' not in message


def test_scene_opening_guidance_keeps_setup_separate_from_later_progress():
    targets = {
        'mvp': ('agent_sw',),
        'reader-sim': ('agent_blind_reader',),
    }
    for workflow, ids in targets.items():
        definition = json.loads((RESOURCES / f'workflows/{workflow}/definition.json').read_text(encoding='utf-8'))
        nodes = {node['id']: node for node in definition['nodes']}
        for identity in ids:
            message = nodes[identity]['first_message']
            assert '交锋开场' in message and '后半段' in message, (workflow, identity)
            if workflow == 'reader-sim':
                assert '首次有实质往来的互动' in message and '听话人刚知道什么' in message
            else:
                assert '自报姓名' in message
    polish = json.loads((RESOURCES / 'workflows/polish/definition.json').read_text(encoding='utf-8'))
    nodes = {node['id']: node for node in polish['nodes']}
    assert '留白、同句新增作用和符合人物的简短回应可以保留' in nodes['agent_sc']['first_message']
    assert '原措辞、对白、指令和事实可以原样保留' in nodes['agent_local_review']['first_message']


@pytest.fixture
def prompt_manager(tmp_path):
    from src.prompts.manager import PromptManager
    document = json.loads((RESOURCES / "prompts.json").read_text(encoding="utf-8"))
    document["agents"]["main"] = {"sections": [{"name": "main", "content": "test"}]}
    config = tmp_path / "prompts.json"
    config.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "cache.json").write_text('{"prompt":"test","version":1}', encoding="utf-8")
    (tmp_path / "history.json").write_text('[]', encoding="utf-8")
    return PromptManager(config_file=config, cache_file=tmp_path / "cache.json",
                         history_file=tmp_path / "history.json")


@pytest.mark.parametrize("agent", PROSE_AGENTS)
def test_enabled_writer_paths_do_not_reintroduce_mechanical_expression_rules(prompt_manager, agent):
    prompt = prompt_manager.get_prompt_text(agent)
    hits = MECHANICAL.findall(prompt)
    assert not hits, f"{agent} still receives contradictory expression rules: {hits}"


def test_workflow_messages_do_not_restore_removed_expression_quotas(prompt_manager):
    count = 0
    for name in ("mvp", "polish"):
        workflow = json.loads((RESOURCES / "workflows" / name / "definition.json").read_text(encoding="utf-8"))
        for node in workflow["nodes"]:
            if node.get("agent_type") not in PROSE_AGENTS:
                continue
            # First messages are combined with this selected agent's enabled
            # sections in production; a later instruction cannot undo a ban.
            assembled = prompt_manager.get_prompt_text(node["agent_type"]) + "\n" + node.get("first_message", "")
            assert not MECHANICAL.search(assembled), f"{name}/{node['id']} restores a removed quota"
            count += 1
    assert count >= 10


@pytest.mark.parametrize('agent', (
    'novel-single-writer', 'novel-multi-scene-writer', 'novel-description-writer',
    'novel-polisher', 'novel-professional-polisher', 'xs2-local-revision-critic',
    'xs2-local-revision-writer', 'xs2-local-revision-reviewer', 'xs2-draft-auditor',
    'xs2-opening-lead',
))
def test_runtime_roles_receive_attention_and_detail_selection_guidance(prompt_manager, agent):
    prompt = prompt_manager.get_prompt_text(agent)
    if agent in {'novel-single-writer', 'novel-multi-scene-writer'}:
        assert '记什么、略过什么' in prompt and '性情和当下处境' in prompt
        assert '例行衔接和已经明白的事可以带过' in prompt
        assert '慢场、铺陈、议论和有意反复按作品需要保留' in prompt
        return
    assert prompt.count('【人物注意力与留白】') == 1
    assert '此刻会注意什么' in prompt
    assert '数字会改变选择' in prompt
    assert '读者能从动作或对白推知' in prompt
    assert '先遮住精确值再读' in prompt
    assert '第一次出现也要核对' in prompt


@pytest.mark.parametrize('agent', (
    'novel-single-writer', 'novel-multi-scene-writer', 'xs2-local-revision-critic',
    'xs2-local-revision-writer', 'xs2-local-revision-reviewer', 'xs2-reader-sim', 'xs2-blind-reader',
))
def test_scene_narration_judges_the_sequence_beyond_individually_useful_actions(prompt_manager, agent):
    prompt = prompt_manager.get_prompt_text(agent)
    assert '逐步登记动作' in prompt
    if agent in {'xs2-local-revision-critic', 'xs2-local-revision-reviewer', 'xs2-reader-sim', 'xs2-blind-reader'}:
        assert '即使中间夹有对白' in prompt and 'action_dilation' in prompt


@pytest.mark.parametrize('agent', ('novel-director', 'novel-story-planner', 'novel-outliner',
                                   'novel-multi-scene-planner', 'novel-multi-scene-writer', 'novel-single-writer',
                                   'xs2-local-revision-critic', 'xs2-local-revision-writer', 'xs2-local-revision-reviewer'))
def test_story_causality_is_grounded_in_existing_world_and_character_state(prompt_manager, agent):
    prompt = prompt_manager.get_prompt_text(agent)
    assert '主角不在场' in prompt and '已确认' in prompt
    assert '所知' in prompt and '独立行动' in prompt


def test_character_voice_examples_are_not_frequency_or_catchphrase_quotas(prompt_manager):
    prompt = prompt_manager.get_prompt_text("novel-character-voice")
    assert not re.search(r"每[一二三四五六七八九十\d]+句[^\n]{0,25}(?:至少|必须|不超过)", prompt)
    # Keep the existing character extraction contract and incomplete-data path.
    for field in ("syntax_fingerprint", "emotion_patterns", "cognitive_bias"):
        assert field in prompt
    assert "待补充" in prompt


def test_style_profiler_examples_cannot_regenerate_prose_sentence_quotas(prompt_manager):
    prompt = prompt_manager.get_prompt_text("novel-style-profiler")
    assert "不得有超过三句" not in prompt


@pytest.mark.parametrize("agent", ("novel-director", "novel-outliner"))
def test_planning_does_not_reintroduce_forced_prose_or_plot_cycles(prompt_manager, agent):
    prompt = prompt_manager.get_prompt_text(agent)
    assert not re.search(
        r"不许连续3章|连续 3 章不同节奏|连续3章同一节奏|强制交替"
        r"|高潮前3-5章|每 10 章 ≥1|每 3 章 ≥1|占70%|占20%|占10%"
        r"|留\s*20%\s*给下一章|每次获得必须有代价|每章必须有对抗力量"
        r"|重要秘密分3-5层释放|蓄力章只能有一个事件",
        prompt,
    ), f"{agent} restores fixed plot or expression quotas"
    # Numerical fields and summaries remain available to downstream code.
    assert "纯 JSON" in prompt
    assert "「情节密度约束」表" not in prompt
    if agent == "novel-director":
        assert "填空字符串并保留该键" in prompt


@pytest.mark.parametrize("agent", ("novel-settler", "novel-volume-outliner", "novel-story-planner"))
def test_scene_and_volume_planning_respect_existing_events_instead_of_filling_quotas(prompt_manager, agent):
    prompt = prompt_manager.get_prompt_text(agent)
    assert not re.search(
        r"至少 3 条，至多 5 条|至少各 1 条|第3个状态转换节点"
        r"|章数必须落在|数量对齐篇幅约束表|每次升级后麻烦一定变大"
        r"|每轮的代价如何递增",
        prompt,
    )
    assert "JSON" in prompt
    if agent == "novel-settler":
        assert "空数组" in prompt
        assert "≤60" in prompt  # renderer field limits are still required


def test_polish_messages_do_not_import_an_unrelated_books_repair_case():
    workflow = json.loads((RESOURCES / "workflows/polish/definition.json").read_text(encoding="utf-8"))
    for node in workflow["nodes"]:
        if node["id"] in {"agent_sc", "agent_pl", "agent_pp"}:
            message = node["first_message"]
            assert not re.search(r"感染观察|现场管控|倒计时提示|每项必要规则说明一次即可", message)
            assert "{{target_word_count}}" in message
            if node['id']=='agent_pp':assert "{{author_feedback_file}}" in message
            else:assert '{{revision_' in message # frozen JSON contains feedback, not a second live file


def _normalizer():
    path = RESOURCES / "script-library/nvl/polish_post/polish_post.py"
    spec = importlib.util.spec_from_file_location("natural_prose_review_contract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.normalize_critique


def test_naturalness_review_still_requires_textual_evidence_and_reading_impact():
    normalize = _normalizer()
    body = "她问工钱何时结。我解释了规矩。她又问。我又解释一遍。"
    review = normalize({"feels_human": False, "issues": [{
        "dimension": "MECHANICAL_RHYTHM", "severity": "medium", "scope": "passage",
        "location": "工钱交涉", "description": "同样的解释轮次取代了对对方追问的回应。",
        "evidence": [body], "impact": "两次追问没有带来新的回答，人物的急迫被同一节拍抹平。",
        "repair": "合并重复说明，在已有追问中保留这次是否结钱的实际回应。",
    }]}, body)
    assert review["blocking_issues"] == [0]
    assert review["issues"][0]["evidence_status"] == "verified"
    assert review["issues"][0]["evidence"] == [body]


def test_rhythm_statistic_alone_cannot_become_an_automatic_rewrite_order():
    body = "她说：‘好。’\n\n我把账合上。"
    review = _normalizer()({"feels_human": False, "issues": [{
        "dimension": "MECHANICAL_RHYTHM", "severity": "medium",
        "description": "句长方差太低。", "evidence": [], "impact": "",
    }]}, body)
    assert review["blocking_issues"] == []
    assert review["issues"][0]["evidence_status"] == "unverified"


@pytest.mark.parametrize('agent,section_name', [
    ('novel-writer', 'natural_prose_contract'),
    ('novel-multi-scene-writer', 'natural_prose_contract'),
    ('novel-single-writer', 'natural_prose_contract'),
    ('novel-dialogue-writer', 'natural_prose_contract'),
    ('novel-storyboard-integrator', 'niw_polish'),
    ('novel-self-critic', 'nsc_dimensions'),
    ('xs2-reader-sim', 'payoff_and_naturalness'),
    ('novel-polisher', 'natural_prose_contract'),
    ('novel-professional-polisher', 'natural_prose_contract'),
])
def test_cross_paragraph_semantic_audit_reaches_each_production_role_once(monkeypatch, agent, section_name):
    """Check effective role/self-edit delivery, not the literary score of any sample."""
    import copy
    from src.agent.definition import AgentDefinition
    from src.session.prompt_builder import PromptBuilder

    agents = json.loads((RESOURCES / 'agents.json').read_text(encoding='utf-8'))['agents']
    prompts = json.loads((RESOURCES / 'prompts.json').read_text(encoding='utf-8'))['agents']
    definition = AgentDefinition(agent_type=agent, **agents[agent])
    monkeypatch.setattr('src.agent.definition.get_agent_definition', lambda _: definition)
    sections = prompts[definition.prompt_template]['sections']
    section = next(s for s in sections if s['name'] == section_name)
    marker = '## 跨段语义回读'
    assert marker in section['content'], (agent, section_name)
    assert section.get('enabled', True)

    class Resources:
        def get_sections(self, template):
            assert template == definition.prompt_template
            return copy.deepcopy(sections)

    actual = PromptBuilder(Resources()).build(agent, is_workflow=True, include_skills=False, include_rules=False)
    assert section['content'] in actual
    assert actual.count(marker) == 1


@pytest.mark.parametrize(('stage', 'node_id', 'review'), [
    ('mvp', 'agent_aw', False),
    ('mvp', 'agent_si', False),
    ('mvp', 'agent_sw', False),
    ('polish', 'agent_pl', False),
    ('polish', 'agent_pp', False),
    ('polish', 'agent_sc', True),
    ('polish', 'agent_local_review', True),
])
def test_scene_voice_checks_reach_the_workflow_roles(monkeypatch, stage, node_id, review):
    from src.agent.definition import AgentDefinition
    from src.session.prompt_builder import PromptBuilder

    workflow = json.loads((RESOURCES / 'workflows' / stage / 'definition.json').read_text(encoding='utf-8'))
    node = next(node for node in workflow['nodes'] if node['id'] == node_id)
    agent = node['agent_type']
    agents = json.loads((RESOURCES / 'agents.json').read_text(encoding='utf-8'))['agents']
    templates = json.loads((RESOURCES / 'prompts.json').read_text(encoding='utf-8'))['agents']
    definition = AgentDefinition(agent_type=agent, **agents[agent])
    monkeypatch.setattr('src.agent.definition.get_agent_definition', lambda _: definition)

    class Resources:
        def get_sections(self, template):
            return templates[template]['sections']

    prompt = PromptBuilder(Resources()).build(agent, is_workflow=True, include_skills=False, include_rules=False)
    if stage == 'mvp':
        assert prompt.count('【叙述者的口气与人物的接话】') == 1
        phrases = ('第一人称', '第三人称贴近人物', '全知叙述', '作者确定的文风',
                   '对白从上一句', '彼此已经知道的多少', '有作用的点题和回环')
    else:
        assert prompt.count('【人物当下的声音与注意】') == 1
        phrases = ('遮住解释再读', '移到另一场', '接错话', '操作清单', '有意回环')
    for phrase in phrases:
        assert phrase in prompt
    if review:
        assert '引用实际承担意思的原文和被怀疑重复的原文' in prompt
        assert '低影响' in prompt


@pytest.mark.parametrize(('stage','node_ids'),[
    ('mvp',('agent_sw','agent_dw','agent_aw','agent_iw','agent_dsw','agent_tw','agent_si',
            'agent_guard_expression_repair')),
    ('reader-sim',('agent_blind_reader',)),
    ('polish',('agent_pp','agent_fragment_review')),
])
def test_dialogue_criteria_reach_initial_writers_and_independent_readers(stage,node_ids):
    workflow=json.loads((RESOURCES/'workflows'/stage/'definition.json').read_text(encoding='utf8'))
    nodes={row['id']:row for row in workflow['nodes']}
    for key in node_ids:
        message=nodes[key]['first_message']
        for phrase in ('【接话与当场说话条件】','实际意图','当时在做什么','有效反问'):
            assert phrase in message, (stage,key,phrase)
    if stage=='mvp':
        schema=nodes['agent_guard_expression_audit']['node_params']['json_output_schema']
        categories=schema['properties']['issues']['items']['properties']['category']['enum']
        assert 'convenient_dialogue' in categories
        audit=nodes['agent_guard_expression_audit']['first_message']
        assert '人物先知道什么再行动' in audit and '动作、停顿' in audit
