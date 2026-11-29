import copy
import pytest

from test_length_quality import policy


def test_failed_task_retains_lease_until_replaced(tmp_path, monkeypatch):
    p = policy()
    guard = p.execution_guard()
    lease = guard.claim(tmp_path, "book/manuscript", "wf/task-A", {"chapter":"0001"})
    state = {"productionLaunchLease": {"lease":lease}}
    task = {"task_id":"task-A","status":"failed"}
    monkeypatch.setattr(p, "execution_guard", lambda: guard)
    monkeypatch.setattr(guard, "release_launch", lambda *_: guard.release(tmp_path, lease))
    monkeypatch.setattr(p, "_recovery_action", lambda *args, **kwargs: None)
    assert p.recovery_action(state, "mvp", task, root=tmp_path) is None
    assert guard.verify_claim(tmp_path, lease) == lease
    monkeypatch.setattr(p, "_recovery_action", lambda *args, **kwargs: {"action":"advance","stage":"mvp"})
    p.recovery_action(state, "mvp", task, root=tmp_path)
    guard.claim(tmp_path, "book/manuscript", "wf/task-B", {"chapter":"0001"})
    with pytest.raises(ValueError, match="LEASE"):
        guard.verify_claim(tmp_path, lease)


def test_prechecked_short_single_draft_still_advances_to_polish(tmp_path, monkeypatch):
    import hashlib
    import json
    from test_book_contract import helper
    p=policy()
    workflow='xs2-novel-flywheel-mvp'
    task_id='task-combined'
    text='他停了停，把灯交过去。'
    body=tmp_path/'story/0001/chapter.md'
    body.parent.mkdir(parents=True)
    body.write_text(text+'\n',encoding='utf-8')
    directory=tmp_path/'cache/draft-guard'/task_id
    directory.mkdir(parents=True)
    audit=directory/'expression-audit.json'
    audit.write_text('{}',encoding='utf-8')
    book=helper()
    receipt={'phase':'expression','body':text,'body_sha256':hashlib.sha256(text.encode()).hexdigest(),
             'audit_sha256':hashlib.sha256(audit.read_bytes()).hexdigest(),'book_contract_sha256':book.digest(book.resolve(tmp_path))}
    (directory/'final-receipt.json').write_text(json.dumps(receipt),encoding='utf-8')
    (directory/'binding.json').write_text(json.dumps({'task_id':task_id,'combined_precheck':True}),encoding='utf-8')
    native={'task_id':task_id,'status':'completed','workspace_override':str(tmp_path),
            'node_states':{node:{'status':'completed'} for node in ('script_guard_finish','script_render_si')}}
    monkeypatch.setattr(p.execution_guard(),'terminal_native_task',lambda *_:native)
    state={'mode':'short','values':{'chapter_number':'0001','target_word_count':'1-50','writer_type':'single'},
           'completed':['mvp'],'refs':{'mvp':{'workflow_id':workflow,'task_id':task_id}}}
    assert p.next_action(tmp_path,state,'mvp')['stage']=='polish'
    assert p.next_action(tmp_path,{**state,'values':{**state['values'],'author_feedback_file':'author.md'}},'mvp')['stage']=='polish'
    body.write_text('本章后来被另行修改。',encoding='utf-8')
    assert p.next_action(tmp_path,state,'mvp')['stage']=='polish'


@pytest.mark.parametrize(('writer','expected'), [('single','whole_chapter'),('muti','auto'),('multi','auto')])
def test_automatic_short_polish_scope_is_bound_at_launch(tmp_path, writer, expected):
    p=policy()
    state={'autoNext':True,'autoArmed':True,'autoController':'server-v1','mode':'short',
           'values':{'chapter_number':'0001','writer_type':writer}}
    definition={'workflow_id':'polish','variables':[{'key':'polish_review_scope','default':'auto'},
                                                   {'key':'polish_pass','default':''}]}
    p.launch_check(tmp_path,state,'polish')
    assert p.parameters(state,definition)=={'polish_review_scope':expected,'polish_pass':'content'}


def test_retired_reader_cannot_start_or_schedule_repair(tmp_path):
    p=policy()
    state={'mode':'short','values':{'chapter_number':'0001'},'readerRepairCount':0}
    with pytest.raises(ValueError, match='读者模式已移除'):
        p.launch_check(tmp_path,state,'reader-sim')
    assert p.next_action(tmp_path,state,'reader-sim')['action']=='pause'


@pytest.mark.parametrize('stage',['post-hoc','export'])
def test_automatic_release_uses_current_body_without_reader_gate(tmp_path,stage):
    from test_length_quality import write
    p=policy()
    state={'values':{'chapter_number':'0001','target_word_count':'1-30'}}
    body=write(tmp_path,'story/0001/chapter.md','「那留下的人呢？」\n\n她停了一下。')
    p.launch_check(tmp_path,state,stage)
    write(tmp_path,'story/0001/reader_report.json','{"verdict":"reject","body_sha256":"old"}')
    p.launch_check(tmp_path,state,stage)
    assert body.read_text(encoding='utf-8')=='「那留下的人呢？」\n\n她停了一下。'
    state['values']['target_word_count']='100-120'
    p.launch_check(tmp_path,state,stage)
    body.unlink()
    with pytest.raises(ValueError,match='正文'):
        p.launch_check(tmp_path,state,stage)


def test_recovery_relaunches_only_known_operational_failures_with_durable_bound():
    p = policy()
    state={'values':{'chapter_number':'0001'},'writerModel':'volcengine:writer','polishModel':'anthropic:polisher'}
    task={'task_id':'old','status':'failed','node_states':{'script':{'status':'failed','error':'Script Library 已漂移，请创建新任务'}}}
    first=p.recovery_action(state,'polish',task)
    assert first['action']=='advance' and first['stage']=='polish'
    assert set(first['reset'])=={'polish','post-hoc','export'}
    updated=copy.deepcopy(state);updated.update(first['updates'])
    second=p.recovery_action(updated,'polish',{**task,'task_id':'second'})
    assert second is not None
    updated.update(second['updates'])
    assert p.recovery_action(updated,'polish',{**task,'task_id':'third'}) is None
    assert updated['writerModel']=='volcengine:writer' and updated['polishModel']=='anthropic:polisher'


def test_recovery_never_restarts_user_stopped_tasks_or_content_rejections():
    p=policy();state={'values':{'chapter_number':'0001'}}
    assert p.recovery_action(state,'polish',{'task_id':'stop','status':'stopped','error':'connection reset'}) is None
    assert p.recovery_action(state,'mvp',{'task_id':'content','status':'failed','error':'人物提前知道账目；重复片段'}) is None


def test_recovery_does_not_spend_budget_twice_for_same_failed_task():
    p=policy();state={'values':{'chapter_number':'0001'}}
    task={'task_id':'summary','status':'failed','error':'开启了 save_output_to_file，但没有最终 AI 输出可保存'}
    first=p.recovery_action(state,'post-hoc',task);state.update(first['updates'])
    assert p.recovery_action(state,'post-hoc',task) is None


@pytest.mark.parametrize('error',[
    'No streaming chunk received for 120.0s (model=gpt-6.1-sol, chunks_received=6). The connection may be alive at the TCP layer but is not producing content.',
    'StreamChunkTimeoutError: incomplete streaming response',
])
def test_native_stream_inactivity_is_bounded_operational_recovery(error):
    p=policy();state={'values':{'chapter_number':'0002'}}
    task={'task_id':'stream-timeout','status':'failed','node_states':{'agent_pl':{'status':'failed','error':error}}}
    result=p.recovery_action(state,'polish',task)
    assert result and result['stage']=='polish'
    state.update(result['updates'])
    assert p.recovery_action(state,'polish',task) is None
    next_result=p.recovery_action(state,'polish',{**task,'task_id':'stream-timeout-2'})
    assert next_result;state.update(next_result['updates'])
    assert p.recovery_action(state,'polish',{**task,'task_id':'stream-timeout-3'}) is None


def test_first_character_model_provider_failure_uses_book_analysis_once(tmp_path):
    p = policy()
    author = {'id': 'agent_short_character', 'node_type': 'agent', 'model_override': 'primary:character'}
    reviewer = {'id': 'agent_card_semantic_review', 'node_type': 'agent'}
    definition = {'nodes': [author, reviewer]}
    draft = tmp_path / 'cache/character-review/task-character/draft'
    draft.mkdir(parents=True)
    state = {'values': {'chapter_number': '0001'}, 'analysisModel': 'fallback:analysis', 'writerModel': 'body:writer'}
    failure = {'status': 'failed', 'error': 'Error code: 500 - InternalServerError', 'session_id': 'failed-session'}
    task = {'task_id': 'task-character', 'status': 'failed', 'snapshot_definition': definition,
            'node_states': {author['id']: failure}}
    assert author['id'] not in p.model_overrides(state, definition, 'character')
    assert p.recovery_action(state, 'character', {**task, 'node_states': {
        author['id']: {**failure, 'error': '角色内容不符合作者设定'}}}, root=tmp_path) is None
    action = p.recovery_action(state, 'character', task, root=tmp_path)
    assert action['stage'] == 'character' and 'build' not in action['reset']
    updated = {**state, **action['updates']}
    assert p.model_overrides(updated, definition, 'character')[author['id']] == 'fallback:analysis'
    assert updated['writerModel'] == state['writerModel']
    assert p.recovery_action(updated, 'character', task, root=tmp_path) is None
    (draft / 'existing-card.json').write_text('{}', encoding='utf-8')
    assert p.recovery_action(state, 'character', task, root=tmp_path) is None


def test_compact_context_overflow_relaunches_only_mvp_with_full_preparation(tmp_path):
    p = policy()
    state = {'mode': 'short', 'values': {'chapter_number': '0001', 'preparation_mode': 'compact',
                                         'target_word_count': '11200-12800', 'human_intent': '保留作者原始设定'}}
    node = {'status': 'failed', 'error': 'ValueError: cache/story-support/context.md 超出轻量完整上下文范围，请选择完整准备；未截断'}
    task = {'task_id': 'task-compact', 'status': 'failed', 'parameter_values': {'preparation_mode': 'compact'},
            'node_states': {'script_short_context': node}}
    variables = [{'key': key, 'type': 'text'} for key in ('preparation_mode', 'target_word_count', 'human_intent')]
    definition = {'workflow_id': 'xs2-novel-flywheel-mvp', 'variables': variables}
    action = p.recovery_action(state, 'mvp', task, root=tmp_path)
    assert action['stage'] == 'mvp' and 'outline' not in action['reset']
    effective = {**state, **action['updates']}
    assert p.parameters(effective, definition) == {'preparation_mode': 'full', 'target_word_count': '11200-12800',
                                                   'human_intent': '保留作者原始设定'}
    assert p.parameters(effective, {**definition, 'workflow_id': 'build'})['preparation_mode'] == 'compact'
    assert p.recovery_action(effective, 'mvp', task, root=tmp_path) is None
    assert p.recovery_action(state, 'mvp', {**task, 'node_states': {'script_short_context': {
        **node, 'error': '缺少 meta/character_profiles.md，请先完成准备'}}}, root=tmp_path) is None
    body = tmp_path / 'story/0001/chapter.md'
    body.parent.mkdir(parents=True)
    body.write_text('已有正文', encoding='utf-8')
    assert p.recovery_action(state, 'mvp', task, root=tmp_path) is None


def test_exhausted_polish_can_archive_unchanged_audited_draft(tmp_path, monkeypatch):
    import hashlib
    import json
    from test_book_contract import helper
    p=policy();root=tmp_path/'book';root.mkdir()
    host=tmp_path/'host';(host/'src').mkdir(parents=True)
    workflow='xs2-novel-flywheel-mvp'; identity='task-draft'
    task_file=host/'data/workflows'/workflow/'tasks'/f'{identity}.json';task_file.parent.mkdir(parents=True)
    task_file.write_text(json.dumps({'task_id':identity,'workflow_id':workflow,'status':'completed','workspace_override':str(root),
        'node_states':{node:{'status':'completed'} for node in ('script_guard_finish','script_render_si')}}),encoding='utf-8')
    monkeypatch.setenv('DETERMINFLOW_PROJECT_DIR',str(host))
    text='已经审核的完整稿。';body=root/'story/0001/chapter.md';body.parent.mkdir(parents=True);body.write_text(text+'\n',encoding='utf-8')
    cache=root/'cache/draft-guard'/identity;cache.mkdir(parents=True)
    audit=cache/'expression-audit.json';audit.write_text('{}',encoding='utf-8')
    book=helper()
    (cache/'final-receipt.json').write_text(json.dumps({'phase':'expression','body':text,'book_contract_sha256':book.digest(book.resolve(root)),
        'body_sha256':hashlib.sha256(text.encode()).hexdigest(),'audit_sha256':hashlib.sha256(audit.read_bytes()).hexdigest()}),encoding='utf-8')
    state={'mode':'short','values':{'chapter_number':'0001','target_word_count':'1-20'},'completed':['mvp'],
           'refs':{'mvp':{'workflow_id':workflow,'task_id':identity}},'polishReviewRecoveries':{'0001':'first-polish'}}
    failed={'task_id':'second-polish','status':'failed','workspace_override':str(root),
            'node_states':{'agent_pl':{'status':'failed','error':'No streaming chunk received for 120.0s'}}}
    assert (p.recovery_action(state,'polish',failed,root=root) or {}).get('stage')!='post-hoc'
    state['values']['writer_type']='muti'
    action=p.recovery_action(state,'polish',failed,root=root)
    assert action['stage']=='post-hoc' and action['reset']==['post-hoc','export']
    decision=action['updates']['polishDecisions']['0001']
    assert decision['draft_task_id']==identity and decision['body_sha256']==hashlib.sha256(body.read_bytes()).hexdigest()
    assert decision['failed_task_id']=='second-polish' and state['completed']==['mvp']
    assert (p.recovery_action({**state,'readerRepairCount':1},'polish',failed,root=root) or {}).get('stage')!='post-hoc'
    body.write_text(text+'正文另有改动。',encoding='utf-8')
    assert (p.recovery_action(state,'polish',failed,root=root) or {}).get('stage')!='post-hoc'
