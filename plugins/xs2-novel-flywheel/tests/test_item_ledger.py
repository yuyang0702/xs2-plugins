import json
import subprocess
import sys

import pytest
from test_story_support import MODULE, ROOT, support


def archive(root, number, text, changes):
    chapter = f"{number:04d}"
    support.write(root, f"story/{chapter}/chapter.md", text)
    support.begin_review(root, chapter)
    support.write(root, support.review_file(chapter, "observer.json"), {"confirmed_state": {}})
    support.write(root, support.review_file(chapter, "arbiter.json"),
                  {"story_confirmed": {}, "item_changes": changes})
    return support.commit(root, chapter)


KEY = {"id": "item-key", "name": "铜钥匙", "aliases": ["鱼钥"],
       "holder": "阿青", "location": "腰袋", "quantity": 1, "unit": "把",
       "condition": "完好", "evidence": "@P0001"}


def test_workflow_requires_a_review_of_items_even_when_the_result_is_empty():
    from src.workflow.output_selection import select_agent_output

    workflow = json.loads((ROOT / "resources/workflows/post-hoc/definition.json").read_text(encoding="utf8"))
    arbiter = next(node for node in workflow["nodes"] if node["id"] == "agent_arb")
    assert "{{story_audit_context}}" in arbiter["first_message"]
    for output, valid in [({"story_confirmed": {}}, False), ({"story_confirmed": {}, "item_changes": []}, True),
                          ({"story_confirmed": {}, "item_changes": [KEY]}, True)]:
        _, error = select_agent_output([{"type": "user", "content": "核对本章"},
                                        {"type": "assistant", "content": json.dumps(output)}], arbiter["node_params"])
        assert bool(error) != valid


def test_dormant_item_reaches_next_writer_and_historical_lookup(tmp_path):
    archive(tmp_path, 1, "阿青把一把完好的铜钥匙塞进腰袋，管它叫鱼钥。", [KEY])
    for number in range(2, 17):
        archive(tmp_path, number, "山里下了一夜的雪。", [])
    support.write(tmp_path, "outline/near_term_outline.md", "### 第17章\n她终于用上鱼钥。")
    ctx = support.prepare_context(tmp_path, "0017", context_mode="serial_chapter")
    for role in ("writer", "director", "audit"):
        text = support.read(tmp_path, ctx["model_context_files"][role])
        assert all(term in text for term in ("鱼钥", "铜钥匙", "腰袋", "完好", "item-key", "0001"))
    last = archive(tmp_path, 17, "鱼钥断了，阿青把它交给林叔，林叔锁进木匣。",
                   [{"id": "item-key", "holder": "林叔", "location": "木匣",
                     "condition": "折断", "evidence": "@P0001"}])
    assert last["items"][0]["quantity"] == 1
    assert last["items"][0]["holder"] == "林叔"
    assert support.commit(tmp_path, "0017") == last
    earlier = subprocess.run([sys.executable, "-X", "utf8", str(MODULE), "items", "--chapter", "0016",
                              "--query", "鱼钥"], cwd=tmp_path, capture_output=True, encoding="utf8", check=True)
    row, = json.loads(earlier.stdout)["items"]
    assert (row["holder"], row["location"], row["source_chapter"]) == ("阿青", "腰袋", "0001")
    ledger = support.read(tmp_path, "meta/item_ledger.md")
    assert all(term in ledger for term in ("0001", "0017", "木匣", "腰袋"))
    support.write(tmp_path, "story/0017/chapter.md", "她改变了主意。")
    support.refresh_archive(tmp_path)
    assert "木匣" not in support.read(tmp_path, "meta/item_ledger.md")


def test_partial_changes_zero_unknown_and_rejected_evidence(tmp_path):
    state = archive(tmp_path, 1, "两枚药丸还在盒底。", [
        {"id": "pills", "name": "药丸", "quantity": 2, "location": "盒底", "evidence": "@P0001"}])
    assert state["items"][0]["holder"] is None
    archive(tmp_path, 2, "两枚药丸全用完了。", [{"id": "pills", "quantity": 0,
            "location": None, "condition": "已耗尽", "evidence": "@P0001"}])
    row, = support.load(tmp_path, "story/0002/confirmed_state.json")["items"]
    assert row["quantity"] == 0 and row["location"] is None
    ledger = support.item_ledger()
    repeated = ledger.apply_changes([row], [{"id": "pills", "quantity": 0, "evidence": "空盒"}],
                                    "0003", lambda value, error: value)
    assert repeated == [row]
    for bad in ({"evidence": "没有这句话"}, {"quantity": -1}, {"quantity": True}, {"id": "typo"}):
        with pytest.raises(ValueError, match="物品"):
            archive(tmp_path, 3, "盒子空着。", [{"id": "pills", "quantity": 0, "evidence": "@P0001", **bad}])
    assert not (tmp_path / "story/0003/confirmed_state.json").exists()


def test_named_old_item_survives_writer_budget_and_flashback_hides_future(tmp_path):
    ledger = support.item_ledger()
    base = {**KEY, "source_chapter": "0001"}
    rows = [{**base, "id": f"item-{i}", "name": f"卷宗{i}", "aliases": []} for i in range(100)]
    rows.append(base)
    states = [{"chapter": "0001", "items": rows, "world_time_key": 50}]
    assert not ledger.opening_items(states, 20)
    ctx = support.context(tmp_path, "0017")
    ctx["items_before"] = ledger.opening_items(states, 50)
    writer = support.chapter_views().render(ctx, "她重新用上鱼钥。", "")["writer"]
    assert "item-key" in writer and "腰袋" in writer
    assert '"item-99"' not in writer
