"""Develop an underlength handoff with the book's writer before prose polishing."""
import json
import re


def sections(text):
    parts=re.split(r'(\r?\n[^\S\r\n]*\r?\n(?:[^\S\r\n]*\r?\n)*)',text)
    if len(parts)==1:
        parts=re.split(r'(\r?\n)',text)
    if len(parts)==1:
        parts=re.split(r'(?<=[。！？])()(?=\S)',text)
    return parts


def prepare(root,chapter,task,target,quality):
    h=quality.handoff()
    _,folder=h.locations(chapter,task)
    proof=h.read(h.file(root,folder+'/input.json'))
    if not proof:return {'development_mode':'skip'}
    if not proof.get('length_from') and proof.get('revision_from'):
        _,previous=h.locations(chapter,proof['revision_from'])
        report=h.read(h.file(root,previous+'/review.json'))
        if (report.get('revision_scope',{}).get('mode')!='unrestricted' or report.get('requires_scope_confirmation')
                or not any(issue.get('code')=='length_out_of_range' for issue in report.get('issues',[]))):
            return {'development_mode':'skip'}
    elif not proof.get('length_from') and not proof.get('writer'):
        return {'development_mode':'skip'}
    path=h.file(root,folder+'/chapter.md')
    raw=path.read_bytes()
    policy=quality.resolve_length(root,target,chapter=chapter,task_id=task)
    measured=quality.measurement(raw,chapter,policy)
    if measured['status']!='short' or not quality.is_blocking(measured):
        return {'development_mode':'skip'}
    manuscript=raw.decode('utf-8-sig')
    paragraphs=sections(manuscript)[::2]
    guide=h.file(root,f'story/{chapter}/single_chapter_guide.md')
    project=h.read(h.file(root,'.novel-project.json')).get('values',{})
    rules = quality.book_rules
    frozen = rules.freeze(root, task, chapter=chapter)
    references=h.file(root,'learning/context/mvp.md')
    plan=h.file(root,'cache/multi/'+str(proof.get('writer',''))+'/plan.json') if proof.get('writer') else None
    budget=(measured['lower']+measured['upper'])//2-measured['actual']
    packet={'本轮任务':f'当前 {measured["actual"]} 实字。以现稿为底，在已有情节内部补写约 {budget} 个汉字，'
             f'净增范围 {measured["add_at_least"]} 至 {measured["upper"]-measured["actual"]}。写出人物怎么验证、如何作选择、选择带来什么。'
             '地点、因果、人物权限与章末落点沿用本章。选有阅读收益的位置，可分几处插入。新增内容将单独审读，避免重述场景和情绪。',
            '交付':'返回 sha256 和 additions。每项 after 是现稿段号，text 只写紧接这段之后、下一段之前的新增小说正文。保留现有章尾。',
            'sha256':measured['body_sha256'],'作者要求':project.get('human_intent',''),
            'book_contract': rules.chapter_view(root, chapter, frozen['contract']),
            '本章纲':guide.read_text(encoding='utf-8-sig') if guide.is_file() else '',
            '分场':h.read(plan) if plan and plan.is_file() else None,
            '写法参考':references.read_text(encoding='utf-8-sig') if references.is_file() else '',
            '现稿':{f'p{i:04}':p for i,p in enumerate(paragraphs,1)}}
    h.save(h.file(root,folder+'/development-input.json'),packet)
    return {'development_mode':'write','development_input':folder+'/development-input.json'}


def compose(root,chapter,task,target,raw_output,quality):
    h=quality.handoff()
    _,folder=h.locations(chapter,task)
    path=h.file(root,folder+'/chapter.md')
    request=h.read(h.file(root,folder+'/development-input.json'))
    payload=json.loads(raw_output)
    receipt=h.file(root,folder+'/development.json')
    previous=h.read(receipt)
    if previous and previous['result']==payload and previous['after']==h.digest(path):
        return previous['measurement']
    if payload.get('sha256')!=request['sha256'] or h.digest(path)!=request['sha256']:
        raise ValueError('请使用本轮现稿 sha256 及其段号')
    slots=request['现稿']
    additions={}
    for row in payload['additions']:
        key=row['after'];text=row['text'].strip()
        if key not in slots or key==next(reversed(slots)) or not text or key in additions:
            raise ValueError('每个插入位置须为章尾之前的一个有效段号，同一段号合并提交')
        if text in '\n\n'.join(slots.values()) or text in additions.values():
            raise ValueError('新增段落与已有正文重复')
        additions[key]=text
    if not additions:raise ValueError('缺少可接入现稿的新增正文')
    before=path.read_bytes()
    pieces=sections(before.decode('utf-8'))
    if len(slots)!=len(pieces[::2]):raise ValueError('续写段落与原稿定位不一致')
    separator='\r\n\r\n' if '\r\n' in before.decode('utf-8') else '\n\n'
    for index,key in enumerate(slots):
        if key in additions:pieces[2*index]+=separator+additions[key]
    candidate=''.join(pieces).encode()
    measured=quality.measurement(candidate,chapter,quality.resolve_length(root,target,chapter=chapter,task_id=task))
    if measured['status']=='long':raise ValueError(f'候选超出上限 {measured["cut_at_least"]} 字，请缩减本轮新增内容')
    entry={'before':request['sha256'],'after':measured['body_sha256'],'result':payload,'measurement':measured}
    h.save(h.file(root,folder+'/development-'+entry['before']+'.json'),entry)
    h.save(receipt,entry)
    h.write(path,candidate)
    return measured
