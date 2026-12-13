import pytest

from chase.store import STATUSES, ChaseError, Store


def test_statuses_are_exactly_four():
    assert STATUSES == ("할 일", "진행 중", "보류", "완료")


def test_load_empty_dir_gives_defaults(tmp_path):
    s = Store.load(tmp_path)
    assert s.projects == [] and s.sessions == {} and s.works == {}
    assert s.oneoffs == [] and s.inbox == []
    assert s.meta == {"counters": {"w": 0, "i": 0}, "last_full_scan": None}


def test_save_roundtrip_korean_not_escaped(store):
    store.works["w0001"] = {"id": "w0001", "title": "제안서 작성"}
    store.save()
    text = (store.root / "data/works/w0001.json").read_text(encoding="utf-8")
    assert "제안서 작성" in text
    assert Store.load(store.root).works["w0001"]["title"] == "제안서 작성"


def test_save_removes_deleted_work_file(store):
    store.works["w0001"] = {"id": "w0001"}
    store.save()
    del store.works["w0001"]
    store.save()
    assert not (store.root / "data/works/w0001.json").exists()


def test_next_id_increments(store):
    assert store.next_id("w") == "w0001" and store.next_id("w") == "w0002"
    assert store.next_id("i") == "i0001"


def test_project_by_alias(store):
    assert store.project("알파사업(구)")["key"] == "ALPHA"
    assert store.project("alpha")["key"] == "ALPHA"


def test_unknown_project_lists_valid_keys(store):
    with pytest.raises(ChaseError) as e:
        store.project("ALPHAA")
    assert "ALPHA" in str(e.value) and "베타" in str(e.value)


def test_unknown_work_raises(store):
    with pytest.raises(ChaseError):
        store.work("w9999")


def test_unknown_session_raises(store):
    with pytest.raises(ChaseError):
        store.session("session_none")
