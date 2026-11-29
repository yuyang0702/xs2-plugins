"""Bind the section editor's assessment to the exact short submission being exported."""
import hashlib
import json
import re


def assess(root, task, stage, cut, submission, lead, path_for, atomic_text):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}', task):
        raise ValueError('分节验收需要本次导出任务编号')
    # Normalise line endings for quoting. The digest still binds the original bytes.
    text = submission.replace('\r\n', '\n').replace('\r', '\n')
    cut = cut.strip()
    body_start = len(lead) + 2 if lead else 0
    if cut and text[body_start:].count(cut) != 1:
        raise ValueError('付费断点须引用投稿正文中唯一出现的连续原文')
    split_at = text.index(cut, body_start) + len(cut) if cut else None
    if cut and not text[split_at:].strip():
        raise ValueError('付费断点后需要正文')
    key = hashlib.sha256(json.dumps([task, submission, lead, cut], ensure_ascii=False).encode()).hexdigest()[:16]
    packet = {'input_id': key, 'boundary': 'paid' if cut else 'story_turn',
              'paid_cut': cut, 'separate_lead': lead, 'submission': text}
    if cut:
        packet['boundary_instruction'] = (
            '作者已指定付费断点，位置就在 paid_cut 引文末尾，即使正文没有付费标记也按此处审读。'
            'before 引用结束在断点处的原文。handoff 评估读者在此付费续读的理由以及后文怎样承接。'
        )
        packet['immediately_before'] = text[max(body_start, split_at - 300):split_at]
        packet['immediately_after'] = text[split_at:split_at + 300]
    base = f'cache/section-review/{task}'
    paths = {'section_input': base + '/input.json', 'section_output': base + '/review.json'}
    source = path_for(root, paths['section_input'])
    output = path_for(root, paths['section_output'])
    if stage == 'prepare':
        if not source.exists() or json.loads(source.read_bytes()) != packet:
            atomic_text(source, json.dumps(packet, ensure_ascii=False, indent=2))
        return {**paths, 'section_required': 'yes'}
    if not source.exists() or json.loads(source.read_bytes()) != packet:
        raise ValueError('投稿稿、导语或断点已变化，请重新分节验收')
    review = json.loads(output.read_bytes())
    keys = ('opening', 'before', 'after', 'ending', 'handoff', 'resolution')
    if (not isinstance(review, dict) or review.get('input_id') != key
            or review.get('verdict') not in ('pass', 'revise')
            or any(not isinstance(review.get(k), str) or not review[k].strip() for k in keys)):
        raise ValueError('分节验收结果缺少本轮来源、引文或阅读判断')
    opening_window = lead or text[:1500]
    if review['opening'] not in opening_window or review['ending'] not in text[-1500:]:
        raise ValueError('开头与结尾的引文须分别出自导语或开篇、结尾')
    before_scope = text[body_start:split_at] if cut else text[body_start:]
    opening_pos = text.index(review['opening'])
    before_pos = before_scope.find(review['before'], max(0, opening_pos - body_start))
    if before_pos < 0:
        raise ValueError('断点前引文不在正文指定范围内')
    after_start = split_at if cut else body_start + before_pos + len(review['before'])
    after_pos = text.find(review['after'], after_start)
    if after_pos < 0:
        raise ValueError('断点后的兑现须有后文原句')
    if text.rfind(review['ending']) < after_pos:
        raise ValueError('结尾引文必须出现在断点后场面或更晚位置')
    if cut and (review['before'] not in before_scope[-1500:]
                or review['after'] not in text[after_start:after_start + 1500]):
        raise ValueError('付费断点两侧须引相邻场面的正文')
    if cut and not before_scope.endswith(review['before']):
        raise ValueError('断点前引文须结束在指定付费断点处')
    if cut and re.search(r'(?:^|[。；;！\n])\s*(?:这里|此处|本篇|本稿|文中|正文中?)?'
                         r'(?:并)?(?:没有|无|不存在|未(?:设置?|指定|提供))(?:明确的?)?付费断点',
                         review['handoff']):
        raise ValueError('承接判断否认了作者指定的付费断点，请结合该断点重新验收')
    if review['verdict'] == 'revise':
        raise ValueError('短篇分节验收需返修：' + str(review.get('revision') or review['handoff']))
    return {**review, 'boundary': packet['boundary'], 'paid_cut': cut, 'review_file': paths['section_output']}
