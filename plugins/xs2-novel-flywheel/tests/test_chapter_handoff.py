import importlib.util
import json
import shutil

import pytest

from test_book_contract import PLUGIN


@pytest.fixture
def handoff():
    path = PLUGIN / 'resources/script-library/xs2/console_service/chapter_handoff.py'
    spec = importlib.util.spec_from_file_location('test_handoff_service', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('existing', [None, b'old official chapter'])
def test_review_controls_publication_and_retries(tmp_path, handoff, existing):
    chapter = '0002'
    root = tmp_path / 'book'
    formal = root / 'story/0002/chapter.md'
    if existing:
        handoff.write(formal, existing)
    handoff.start(root, 'mvp', chapter, 'writer')
    with pytest.raises(ValueError, match='尚未完成'):
        handoff.start(root, 'polish', chapter, 'polisher')
    new = root / 'cache/chapter-handoff/0002/writer/writer.md'
    handoff.write(new, b'fresh chapter')
    handoff.finish_writer(root, chapter, 'writer')
    copied = tmp_path / 'other-book'
    shutil.copytree(root, copied)
    with pytest.raises(ValueError, match='另一作品'):
        handoff.start(copied, 'polish', chapter, 'polisher')
    handoff.start(root, 'polish', chapter, 'polisher')
    candidate = root / handoff.work_body(root, chapter, 'polisher')
    assert candidate.read_bytes() == new.read_bytes()
    handoff.write(candidate, b'polished chapter')
    handoff.start(root, 'polish', chapter, 'polisher')
    assert candidate.read_bytes() == b'polished chapter'
    report = {'chapter_number': chapter, 'review_binding': {'task_id': 'polisher'},
              'body_sha256': handoff.digest(candidate), 'length_check': {}, 'quality_verdict': 'pass', 'verdict': 'pass'}
    for changes in ({'verdict':'revise'}, {'body_sha256':'old'}, {'review_binding':{'task_id':'previous'}},
                    {'requires_scope_confirmation': True}):
        handoff.save(candidate.with_name('review.json'), report | changes)
        with pytest.raises(ValueError):
            handoff.publish(root, chapter, 'polisher')
        assert (formal.read_bytes() if formal.exists() else None) == existing
    handoff.save(candidate.with_name('review.json'), report)
    handoff.publish(root, chapter, 'polisher')
    handoff.publish(root, chapter, 'polisher')
    assert formal.read_bytes() == b'polished chapter'
    assert json.loads(formal.with_name('reader_report.json').read_bytes()) == report
    if existing:
        assert candidate.with_name('previous.md').read_bytes() == existing


def test_new_writer_invalidates_prior_polisher(tmp_path, handoff):
    handoff.write(tmp_path/'story/0001/chapter.md', b'old')
    handoff.start(tmp_path, 'polish', '0001', 'prior')
    handoff.start(tmp_path, 'mvp', '0001', 'next')
    with pytest.raises(ValueError):
        handoff.publish(tmp_path, '0001', 'prior')
    assert (tmp_path/'story/0001/chapter.md').read_bytes() == b'old'


def test_revision_continues_exact_independently_reviewed_candidate(tmp_path, handoff):
    formal = tmp_path/'story/0001/chapter.md'
    handoff.write(formal, b'original')
    handoff.start(tmp_path, 'polish', '0001', 'first')
    candidate = tmp_path/handoff.work_body(tmp_path,'0001','first')
    handoff.write(candidate, b'polished')
    report = {'verdict':'revise','review_binding':{'task_id':'first'},'chapter_number':'0001',
              'revision_scope':{'mode':'unrestricted'},'body_sha256':handoff.digest(candidate)}
    handoff.save(candidate.with_name('review.json'), report | {'requires_scope_confirmation':True})
    with pytest.raises(ValueError,match='返修范围'):
        handoff.start(tmp_path,'polish','0001','second')
    handoff.save(candidate.with_name('review.json'),report)
    handoff.start(tmp_path,'polish','0001','second')
    new = tmp_path/handoff.work_body(tmp_path,'0001','second')
    assert new.read_bytes() == b'polished'
    assert handoff.read(new.with_name('input.json'))['revision_report_sha256'] == handoff.digest(candidate.with_name('review.json'))
    assert formal.read_bytes() == b'original'


def test_polish_handoff_outputs_preserve_frozen_launch_inputs(tmp_path):
    from test_production_preflight import module
    guard = module()
    definition = json.loads((PLUGIN / 'resources/workflows/polish/definition.json').read_bytes())
    launch = {'chapter_number': '0001'}
    working = 'cache/chapter-handoff/0001/task-polish/chapter.md'
    after = dict(launch, handoff_body=working, chapter_file=working)
    assert guard._input_parameters(tmp_path, definition, after) == guard._input_parameters(tmp_path, definition, launch)


@pytest.mark.parametrize('legacy', [{}, {'snapshot_definition': None}])
def test_legacy_tasks_without_snapshots_use_formal_manuscript(legacy):
    from test_production_preflight import module
    guard = module()
    assert not guard.uses_handoff(legacy)
    definition = json.loads((PLUGIN / 'resources/workflows/polish/definition.json').read_bytes())
    assert guard.uses_handoff({'snapshot_definition': definition})
