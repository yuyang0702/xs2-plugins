import hashlib
import json

import pytest

from test_prose_policy import policy, write


def sample(root, *, chapter='0001', kind='favorite', scene='', excerpt='天冷了。', **extra):
    path = write(root, f'story/{chapter}/chapter.md', '\ufeff开场\r\n\r\n' + excerpt.replace('\n', '\r\n') + '\r\n')
    return dict(chapter=chapter, expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                kind=kind, scene=scene, excerpt=excerpt, guidance='说完就停。', **extra)


def test_memory_stays_with_the_book_and_checks_author_selection(tmp_path):
    api = policy()
    other = tmp_path/'other'
    other.mkdir()
    data = sample(tmp_path, excerpt='第一句。\n第二句。')
    add = getattr(api, 'save_sample', None)
    assert callable(add), '缺少保存正文选段的接口'
    assert api.read_samples(tmp_path) == []
    saved = add(tmp_path, **data)
    assert saved[0]['excerpt'] == '第一句。\n第二句。'
    assert add(tmp_path, **data) == saved
    assert api.read_samples(other) == []
    with pytest.raises(ValueError, match='正文'):
        add(tmp_path, **{**data, 'excerpt':'并不存在的内容'})
    with pytest.raises(ValueError, match='版本'):
        add(tmp_path, **{**data, 'expected_sha256':'f'*64})
    assert api.read_samples(tmp_path) == saved
    assert api.remove_sample(tmp_path, saved[0]['id']) == []
    assert api.read_samples(tmp_path) == []


def test_writer_selects_applicable_samples_without_copying_negative_or_future_prose(tmp_path):
    api = policy()
    build = getattr(api, 'build_writer_context', None)
    assert callable(build), '缺少写手资料组装'
    for i, (kind, text, scene, advice) in enumerate([
            ('favorite', '跑到终点。', '体育比赛', '冲刺时换气'),
            ('stiff', '不要出现在提示中的生硬句子。', '', '留一点迟疑'),
            ('revision', '旧版已作废。', '赶车', '迟到时嘴硬'),
            ('vivid', '第五章才知道的事。', '', '揭露身世')], 1):
        data = sample(tmp_path, chapter='0005' if i==4 else f'{i:04d}', kind=kind, scene=scene, excerpt=text)
        data.update(guidance=advice, replacement='末班车也不等我。' if kind=='revision' else '')
        api.save_sample(tmp_path, **data)
    msg = build(tmp_path, '0004', '雨里赶车。', '雨里赶车。')
    assert '末班车也不等我。' in msg and '迟到时嘴硬' in msg and '留一点迟疑' in msg
    for forbidden in ('第五章才知道的事','揭露身世','生硬句子','旧版已作废','跑到终点','冲刺时换气'):
        assert forbidden not in msg
    assert len(msg) < 1600
    assert '末班车也不等我。' not in build(tmp_path, '0004', '独自吃饭。', '吃饭')


def test_manual_changes_need_real_selection_and_distinct_replacement(tmp_path):
    api = policy()
    add = getattr(api, 'save_sample', None)
    assert callable(add)
    data = sample(tmp_path, kind='revision')
    for replacement in ('', '天冷了。', '  '):
        with pytest.raises(ValueError):
            add(tmp_path, **data, replacement=replacement)
    assert add(tmp_path, **{**data, 'excerpt':'改前。'}, replacement='天冷了。')[0]['kind']=='revision'


def test_no_repeated_author_instruction_and_no_blind_paragraph_dedup(tmp_path):
    api = policy()
    build = getattr(api, 'build_writer_context', None)
    assert callable(build)
    intent = '留下拍照和付款，人物暂时误认自己走错路。'
    msg = f'【本章写作资料】\n正文先交代：{intent}\n\n【作者本次要求】\n{intent}\n\n【本次分场与人物反应】\n等一下。\n等一下。'
    out = build(tmp_path, '0001', msg, intent)
    assert out.count(intent)==1 and out.count('等一下。')==2
    assert '【作者本次要求】' in build(tmp_path,'0001',msg.replace('正文先交代：'+intent, '其他资料'),intent)


def test_corrupt_book_memory_does_not_get_replaced(tmp_path):
    api = policy()
    add = getattr(api, 'save_sample', None)
    assert callable(add)
    data=sample(tmp_path)
    path=write(tmp_path,'learning/prose_policy/samples.json', '{"items": [')
    with pytest.raises(ValueError):
        add(tmp_path, **data)
    assert path.read_text(encoding='utf8')=='{"items": ['
