import json
import sys
from pathlib import Path

import pytest

from test_opening_lead_and_narrative_review import exporter, write


BODY = '桥下传来哭声。\n\n她伸手摸向桥板。\n\n她摸到半封信。\n\n她拿信敲响了家门。'


def test_short_gateway_never_marks_the_shared_production_finish_skipped():
    workflow = Path(__file__).resolve().parents[1] / 'resources/workflows/export/definition.json'
    graph = json.loads(workflow.read_bytes())
    alternatives = {e['target'] for e in graph['edges'] if e['source'] == 'gw_short_sections'}
    assert 'script_production_finish' not in alternatives


def prepare(root, monkeypatch, cut='她伸手摸向桥板。'):
    monkeypatch.chdir(root)
    write(root, '.novel-project.json', {'mode': 'short', 'values': {}})
    write(root, 'story/0001/chapter.md', BODY)
    module = exporter()
    report = module.build_manuscript('export/manuscript.md', 'export/manifest.json',
                                     task_id='test', sections='prepare', cut=cut)
    assert not (root / 'export/manifest.json').exists()
    packet = json.loads((root / report['section_input']).read_bytes())
    review = {'input_id': packet['input_id'], 'verdict': 'pass',
              'opening': '桥下传来哭声。', 'before': '她伸手摸向桥板。',
              'after': '她摸到半封信。', 'ending': '她拿信敲响了家门。',
              'handoff': '寻找哭声的动作有了线索。', 'resolution': '信把人带回家门。', 'revision': ''}
    return module, report, review


def test_native_omitted_optional_parameters(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write(tmp_path, 'story/0001/chapter.md', BODY)
    write(tmp_path, '.novel-project.json', {'mode': 'short', 'values': {}})
    monkeypatch.setattr(sys, 'argv', ['export', 'build', '--task-id', 'native-test',
        '--sections', 'prepare', '--paid-cut', '{{paid_cut}}', '--opening-lead', 'omit',
        '--lead-binding', '{{opening_lead_binding}}', '--lead-review', '{{opening_lead_review}}'])
    assert exporter().main() == 0
    packet = json.loads((tmp_path / 'cache/section-review/native-test/input.json').read_bytes())
    assert packet['boundary'] == 'story_turn'


@pytest.mark.parametrize('cut,kind', [('她伸手摸向桥板。', 'paid'), ('', 'story_turn')])
def test_publish_only_after_anchored_section_read(tmp_path, monkeypatch, cut, kind):
    module, paths, review = prepare(tmp_path, monkeypatch, cut)
    write(tmp_path, paths['section_output'], review)
    published = module.build_manuscript('export/manuscript.md', 'export/manifest.json',
                                        task_id='test', sections='accept', cut=cut)
    assert published['section_review']['boundary'] == kind
    assert published['section_review']['handoff'] == review['handoff']
    assert (tmp_path / 'export/知乎投稿正文.txt').read_text(encoding='utf8') == BODY


@pytest.mark.parametrize('fault', ['fabrication', 'stale', 'wrong_side', 'early_ending',
                                   'denies_paid_cut', 'ends_before_cut', 'revise', 'other_run'])
def test_invalid_section_review_cannot_publish(tmp_path, monkeypatch, fault):
    module, paths, review = prepare(tmp_path, monkeypatch)
    if fault == 'fabrication':
        review['ending'] = '假的引文'
    elif fault == 'stale':
        write(tmp_path, 'story/0001/chapter.md', BODY + '又来了一人。')
    elif fault == 'wrong_side':
        review['after'] = review['opening']
    elif fault == 'early_ending':
        review['ending'] = review['opening']
    elif fault == 'denies_paid_cut':
        review['handoff'] = '这里没有付费断点；最重要的转折是她找到了信。'
    elif fault == 'ends_before_cut':
        review['before'] = '她伸手'
    elif fault == 'revise':
        review.update(verdict='revise', revision='交代信是谁留下的。')
    else:
        review['input_id'] = 'different'
    write(tmp_path, paths['section_output'], review)
    with pytest.raises(ValueError):
        module.build_manuscript('export/manuscript.md', 'export/manifest.json',
                                task_id='test', sections='accept', cut='她伸手摸向桥板。')
    assert not (tmp_path / 'export/manifest.json').exists()
