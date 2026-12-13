import pytest

from chase.ledger import (add_relation, create_work, edit_work, inbox_classify, inbox_done, inbox_relation,
                          log_manual, log_oneoff, log_session, merge_works, move_session, promote_oneoffs,
                          resolve, set_status)
from chase.store import ChaseError


def test_create_work_validates(seeded):
    w = create_work(seeded, "제안서 작성", "alpha", today="2026-11-24")
    assert seeded.works[w]["project"] == "ALPHA" and seeded.works[w]["status"] == "진행 중"
    assert seeded.works[w]["created"] == "2026-11-24"
    with pytest.raises(ChaseError):
        create_work(seeded, "x", "ALPHA", status="진행")
    with pytest.raises(ChaseError):
        create_work(seeded, "  ", "ALPHA")


def test_create_work_rejects_duplicate_title_in_project(seeded):
    w = create_work(seeded, "제안서 작성", "ALPHA")
    with pytest.raises(ChaseError) as e:
        create_work(seeded, "제안서 작성", "alpha")
    assert w in str(e.value)
    create_work(seeded, "제안서 작성", "베타")  # 다른 프로젝트면 괜찮다


def test_log_session_upserts_same_day(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    log_session(seeded, "session_A", "초안", work_id=w)
    log_session(seeded, "session_A", "초안과 5장 수정")
    log = seeded.works[w]["log"]
    assert len(log) == 1 and log[0] == {"date": "2026-11-24", "session_id": "session_A",
                                        "session_title": "시험 세션", "source": "session", "summary": "초안과 5장 수정"}
    s = seeded.sessions["session_A"]
    assert (s["placement"], s["work_id"], s["collected_updated_at"]) == ("work", w, s["updated_at"])


def test_log_session_new_day_appends(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    log_session(seeded, "session_A", "1일차", work_id=w)
    seeded.sessions["session_A"]["updated_at"] = "2026-11-25T02:00:00Z"
    log_session(seeded, "session_A", "2일차")
    assert [e["date"] for e in seeded.works[w]["log"]] == ["2026-11-24", "2026-11-25"]


def test_log_keeps_dates_in_order(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    log_session(seeded, "session_A", "뒤", work_id=w)           # 11/24
    log_session(seeded, "session_B", "앞", work_id=w)           # 11/20
    log_manual(seeded, w, "2026-11-22", "전화 회의")
    assert [e["date"] for e in seeded.works[w]["log"]] == ["2026-11-20", "2026-11-22", "2026-11-24"]


def test_log_session_without_work_errors(seeded):
    with pytest.raises(ChaseError):
        log_session(seeded, "session_A", "x")


def test_log_session_rejects_empty_summary_and_bad_date(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    with pytest.raises(ChaseError):
        log_session(seeded, "session_A", "   ", work_id=w)
    with pytest.raises(ChaseError):
        log_session(seeded, "session_A", "x", work_id=w, date="11/24")


def test_log_session_starts_todo_card(seeded):
    w = create_work(seeded, "제안서", "ALPHA", status="할 일")
    log_session(seeded, "session_A", "착수", work_id=w)
    assert seeded.works[w]["status"] == "진행 중"


def test_log_session_does_not_reopen_done_card(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    set_status(seeded, w, "완료", "2026-11-21")
    log_session(seeded, "session_A", "오타 수정", work_id=w)
    assert (seeded.works[w]["status"], seeded.works[w]["completed"]) == ("완료", "2026-11-21")


def test_confirmed_session_not_reassigned(seeded):
    w1 = create_work(seeded, "A", "ALPHA")
    w2 = create_work(seeded, "B", "ALPHA")
    log_session(seeded, "session_A", "x", work_id=w1)
    move_session(seeded, "session_A", w2)
    with pytest.raises(ChaseError):
        log_session(seeded, "session_A", "y", work_id=w1)
    assert seeded.works[w1]["log"] == [] and len(seeded.works[w2]["log"]) == 1
    log_session(seeded, "session_A", "y", work_id=w1, confirm=True)   # 사용자가 시킨 경우
    assert len(seeded.works[w1]["log"]) == 1 and seeded.works[w2]["log"] == []


def test_unconfirmed_session_reassignment_carries_records(seeded):
    w1 = create_work(seeded, "A", "ALPHA")
    w2 = create_work(seeded, "B", "ALPHA")
    log_session(seeded, "session_A", "1", work_id=w1)
    seeded.sessions["session_A"]["updated_at"] = "2026-11-25T02:00:00Z"
    log_session(seeded, "session_A", "2", work_id=w2)
    assert seeded.works[w1]["log"] == [] and [e["summary"] for e in seeded.works[w2]["log"]] == ["1", "2"]
    assert seeded.sessions["session_A"]["confirmed"] is False


def test_log_manual_allows_same_day(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    log_manual(seeded, w, "2026-11-22", "전화 회의")
    log_manual(seeded, w, "2026-11-22", "자료 수령")
    assert [(e["session_id"], e["source"]) for e in seeded.works[w]["log"]] == [(None, "manual")] * 2


def test_oneoff_then_promote(seeded):
    log_oneoff(seeded, "session_A", "ALPHA", "통계 조회")
    log_oneoff(seeded, "session_A", "alpha", "통계 조회·표 작성")
    assert len(seeded.oneoffs) == 1 and seeded.oneoffs[0]["project"] == "ALPHA"
    assert seeded.sessions["session_A"]["placement"] == "oneoff"
    assert seeded.sessions["session_A"]["collected_updated_at"] == seeded.sessions["session_A"]["updated_at"]
    w = promote_oneoffs(seeded, ["session_A"], "요금 분석", "ALPHA")
    assert seeded.oneoffs == [] and seeded.works[w]["log"][0]["summary"] == "통계 조회·표 작성"
    assert seeded.sessions["session_A"]["work_id"] == w and seeded.works[w]["created"] == "2026-11-24"


def test_promote_unknown_oneoff_changes_nothing(seeded):
    log_oneoff(seeded, "session_A", "ALPHA", "통계 조회")
    with pytest.raises(ChaseError):
        promote_oneoffs(seeded, ["session_A", "session_B"], "요금 분석", "ALPHA")
    assert len(seeded.oneoffs) == 1 and seeded.works == {}


def test_oneoff_refused_for_session_already_on_card(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    log_session(seeded, "session_A", "x", work_id=w)
    with pytest.raises(ChaseError):
        log_oneoff(seeded, "session_A", "ALPHA", "y")


def test_oneoff_session_later_joins_card(seeded):
    log_oneoff(seeded, "session_A", "ALPHA", "1일차")
    w = create_work(seeded, "제안서", "ALPHA")
    seeded.sessions["session_A"]["updated_at"] = "2026-11-25T02:00:00Z"
    log_session(seeded, "session_A", "2일차", work_id=w)
    assert seeded.oneoffs == [] and [e["summary"] for e in seeded.works[w]["log"]] == ["1일차", "2일차"]


def test_inbox_classify_accumulates_and_accept(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    i = inbox_classify(seeded, "session_A", guess=w, reason="제목이 모호", summary="1일차")
    assert seeded.sessions["session_A"]["placement"] == "inbox"
    seeded.sessions["session_A"]["updated_at"] = "2026-11-25T02:00:00Z"
    assert inbox_classify(seeded, "session_A", guess=w, reason="제목이 모호", summary="2일차") == i
    assert seeded.works[w]["log"] == []
    resolve(seeded, i, accept=True, work_id=w)
    assert [e["summary"] for e in seeded.works[w]["log"]] == ["1일차", "2일차"]
    assert seeded.sessions["session_A"]["confirmed"] is True and seeded.sessions["session_A"]["work_id"] == w
    assert [x for x in seeded.inbox if x["open"]] == []


def test_inbox_classify_accept_needs_work(seeded):
    i = inbox_classify(seeded, "session_A", guess="", reason="?", summary="x")
    with pytest.raises(ChaseError):
        resolve(seeded, i, accept=True)


def test_inbox_classify_reject_ignores_session(seeded):
    i = inbox_classify(seeded, "session_A", guess="", reason="?", summary="x")
    resolve(seeded, i, accept=False)
    assert seeded.sessions["session_A"]["placement"] == "ignored"
    with pytest.raises(ChaseError):
        resolve(seeded, i, accept=False)          # 이미 닫힌 항목


def test_log_session_refuses_inbox_session_without_confirm(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    inbox_classify(seeded, "session_A", guess=w, reason="?", summary="1일차")
    with pytest.raises(ChaseError):
        log_session(seeded, "session_A", "2일차", work_id=w)


def test_inbox_done_dedup_and_accept(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    assert inbox_done(seeded, w) == inbox_done(seeded, w)
    resolve(seeded, inbox_done(seeded, w), accept=True, today="2026-12-13")
    assert (seeded.works[w]["status"], seeded.works[w]["completed"]) == ("완료", "2026-12-13")


def test_inbox_done_rejected_stays_quiet_until_new_activity(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    log_session(seeded, "session_B", "초안", work_id=w)                # 11/20
    i = inbox_done(seeded, w)
    resolve(seeded, i, accept=False, today="2026-12-10")
    assert inbox_done(seeded, w) == i and [x for x in seeded.inbox if x["open"]] == []
    log_manual(seeded, w, "2026-12-11", "추가 작업")
    j = inbox_done(seeded, w)
    assert j != i and [x["id"] for x in seeded.inbox if x["open"]] == [j]


def test_inbox_relation_dedup_and_accept(seeded):
    a = create_work(seeded, "제안서", "ALPHA")
    b = create_work(seeded, "검토", "ALPHA")
    i = inbox_relation(seeded, a, b, "선행", "자료목록 9장")
    assert inbox_relation(seeded, a, b, "선행", "다른 근거") == i
    assert inbox_relation(seeded, b, a, "후속", "뒤집어 말한 같은 관계") == i
    resolve(seeded, i, accept=True)
    assert seeded.works[a]["related"] == [{"id": b, "type": "선행", "evidence": "자료목록 9장"}]
    assert inbox_relation(seeded, a, b, "선행", "또") == i and [x for x in seeded.inbox if x["open"]] == []


def test_set_status_hold_cycle(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    with pytest.raises(ChaseError):
        set_status(seeded, w, "보류", "2026-11-20")
    set_status(seeded, w, "보류", "2026-11-20", reason="고객 회신 대기")
    set_status(seeded, w, "진행 중", "2026-12-01")
    assert seeded.works[w]["holds"] == [{"from": "2026-11-20", "to": "2026-12-01", "reason": "고객 회신 대기"}]


def test_set_status_done_and_back(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    set_status(seeded, w, "완료", "2026-12-01")
    assert seeded.works[w]["completed"] == "2026-12-01"
    set_status(seeded, w, "진행 중", "2026-12-05")
    assert seeded.works[w]["completed"] is None
    with pytest.raises(ChaseError) as e:
        set_status(seeded, w, "끝", "2026-12-05")
    assert "할 일" in str(e.value)


def test_set_status_done_closes_open_done_proposal(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    inbox_done(seeded, w)
    set_status(seeded, w, "완료", "2026-12-01")
    assert [x for x in seeded.inbox if x["open"]] == []


def test_add_relation_reciprocal_once(seeded):
    a = create_work(seeded, "제안서", "ALPHA")
    b = create_work(seeded, "검토", "ALPHA")
    add_relation(seeded, a, b, "선행", "자료목록 9장")
    add_relation(seeded, a, b, "선행", "자료목록 9장")
    assert seeded.works[a]["related"] == [{"id": b, "type": "선행", "evidence": "자료목록 9장"}]
    assert seeded.works[b]["related"] == [{"id": a, "type": "후속", "evidence": "자료목록 9장"}]
    with pytest.raises(ChaseError):
        add_relation(seeded, a, a, "참조")
    with pytest.raises(ChaseError):
        add_relation(seeded, a, b, "관련")


def test_merge_works_repoints_everything(seeded):
    a = create_work(seeded, "영상", "베타")
    b = create_work(seeded, "발표 준비", "베타")
    c = create_work(seeded, "다른 일", "ALPHA")
    log_session(seeded, "session_A", "영상 v11", work_id=a)
    add_relation(seeded, c, a, "참조")
    add_relation(seeded, a, b, "후속")          # 합치면 자기 자신을 가리키게 되는 관계
    merge_works(seeded, a, b)
    assert a not in seeded.works and seeded.sessions["session_A"]["work_id"] == b
    assert seeded.works[b]["log"][0]["summary"] == "영상 v11"
    assert seeded.works[c]["related"][0]["id"] == b
    assert seeded.works[b]["related"] == [{"id": c, "type": "참조", "evidence": ""}]
    with pytest.raises(ChaseError):
        merge_works(seeded, b, b)


def test_merge_works_keeps_dst_entry_on_same_key(seeded):
    a = create_work(seeded, "A", "ALPHA")
    b = create_work(seeded, "B", "ALPHA")
    seeded.works[a]["log"].append({"date": "2026-11-24", "session_id": "session_A", "session_title": "t",
                                   "source": "session", "summary": "src"})
    seeded.works[b]["log"].append({"date": "2026-11-24", "session_id": "session_A", "session_title": "t",
                                   "source": "session", "summary": "dst"})
    merge_works(seeded, a, b)
    assert [e["summary"] for e in seeded.works[b]["log"]] == ["dst"]


def test_move_session_carries_all_dates(seeded):
    a = create_work(seeded, "A", "ALPHA")
    b = create_work(seeded, "B", "ALPHA")
    log_session(seeded, "session_A", "1", work_id=a)
    seeded.sessions["session_A"]["updated_at"] = "2026-11-25T02:00:00Z"
    log_session(seeded, "session_A", "2")
    move_session(seeded, "session_A", b)
    assert seeded.works[a]["log"] == [] and len(seeded.works[b]["log"]) == 2
    assert seeded.sessions["session_A"]["confirmed"] is True


def test_move_session_from_inbox_closes_item(seeded):
    b = create_work(seeded, "B", "ALPHA")
    inbox_classify(seeded, "session_A", guess="", reason="?", summary="1일차")
    move_session(seeded, "session_A", b)
    assert [x for x in seeded.inbox if x["open"]] == [] and seeded.works[b]["log"][0]["summary"] == "1일차"


def test_edit_work(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    edit_work(seeded, w, title="제안서 v2", project="베타", purpose="수주", notes="메모",
              add_todo="표지 만들기", add_deliverable="제안서.pdf", add_vault_path="01_Projects/베타/제안")
    edit_work(seeded, w, add_todo="목차 확정")
    edit_work(seeded, w, done_todo="표지 만들기")
    c = seeded.works[w]
    assert (c["title"], c["project"], c["purpose"], c["notes"]) == ("제안서 v2", "베타", "수주", "메모")
    assert c["todos"] == [{"text": "표지 만들기", "done": True}, {"text": "목차 확정", "done": False}]
    assert c["deliverables"] == ["제안서.pdf"] and c["vault_paths"] == ["01_Projects/베타/제안"]
    with pytest.raises(ChaseError):
        edit_work(seeded, w, done_todo="없는 할 일")


# ---- 여러 날에 걸친 세션을 처음 볼 때 ----
def _long_session(seeded):
    """11/20에 시작해 11/24까지 움직였는데 오늘 처음 본 세션."""
    seeded.sessions["session_A"]["created_at"] = "2026-11-20T01:00:00Z"
    return create_work(seeded, "제안서", "ALPHA")


def test_first_log_of_multi_day_session_keeps_its_start(seeded):
    w = _long_session(seeded)
    log_session(seeded, "session_A", "초안부터 5장까지", work_id=w)
    assert seeded.works[w]["log"][0]["since"] == "2026-11-20" and seeded.works[w]["log"][0]["date"] == "2026-11-24"
    log_session(seeded, "session_A", "초안부터 5장까지 (다시 기록)")          # 같은 날 다시 기록해도 시작은 남는다
    assert len(seeded.works[w]["log"]) == 1 and seeded.works[w]["log"][0]["since"] == "2026-11-20"


def test_next_day_log_has_no_span(seeded):
    w = _long_session(seeded)
    log_session(seeded, "session_A", "1", work_id=w)
    seeded.sessions["session_A"]["updated_at"] = "2026-11-25T02:00:00Z"
    log_session(seeded, "session_A", "2")
    assert "since" not in seeded.works[w]["log"][1]


def test_resumed_session_under_daily_collection_has_no_span(seeded):
    """세션이 쉬다가 다시 움직였고 그 사이 수집은 매일 돌았다 → 기간으로 묶지 않고 공백이 보여야 한다."""
    from chase.timeline import gaps
    w = _long_session(seeded)
    log_session(seeded, "session_A", "1", work_id=w)                         # 11/24
    s = seeded.sessions["session_A"]
    s.update(updated_at="2026-12-10T02:00:00Z", quiet_until="2026-12-09T18:17:00Z")   # 전날 수집 때는 그대로였다
    log_session(seeded, "session_A", "2")
    assert "since" not in seeded.works[w]["log"][1]
    assert gaps(seeded.works[w]) == [{"from": "2026-11-24", "to": "2026-12-10", "days": 16}]
    assert "quiet_until" not in s


def test_log_after_collection_really_skipped_days_spans(seeded):
    w = _long_session(seeded)
    log_session(seeded, "session_A", "1", work_id=w)
    s = seeded.sessions["session_A"]
    s.update(updated_at="2026-12-10T02:00:00Z", quiet_until="2026-11-30T18:17:00Z")   # 마지막 수집이 12/01 새벽
    log_session(seeded, "session_A", "2")
    assert seeded.works[w]["log"][1]["since"] == "2026-12-01"


def test_log_without_any_finished_run_spans_from_last_record(seeded):
    w = _long_session(seeded)
    log_session(seeded, "session_A", "1", work_id=w)
    seeded.sessions["session_A"]["updated_at"] = "2026-11-28T02:00:00Z"
    log_session(seeded, "session_A", "2")
    assert seeded.works[w]["log"][1]["since"] == "2026-11-24"


def test_explicit_date_never_spans(seeded):
    w = _long_session(seeded)
    log_session(seeded, "session_A", "x", work_id=w, date="2026-11-22")
    assert "since" not in seeded.works[w]["log"][0]


def test_span_survives_inbox_and_move(seeded):
    w = _long_session(seeded)
    i = inbox_classify(seeded, "session_A", guess="", reason="?", summary="x")
    resolve(seeded, i, accept=True, work_id=w)
    assert seeded.works[w]["log"][0]["since"] == "2026-11-20"
    w2 = create_work(seeded, "다른 카드", "ALPHA")
    move_session(seeded, "session_A", w2)
    assert seeded.works[w2]["log"][0]["since"] == "2026-11-20"


# ---- 최종 검토에서 나온 것 ----
def test_session_without_times_needs_explicit_date(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    seeded.sessions["session_A"].update(created_at="", updated_at="")
    with pytest.raises(ChaseError):
        log_session(seeded, "session_A", "x", work_id=w)
    with pytest.raises(ChaseError):
        log_oneoff(seeded, "session_A", "ALPHA", "x")
    log_session(seeded, "session_A", "x", work_id=w, date="2026-11-24")
    assert len(seeded.works[w]["log"]) == 1


def test_reject_then_move_recovers_the_records(seeded):
    from chase.sessions import pending
    w = create_work(seeded, "제안서", "ALPHA")
    i = inbox_classify(seeded, "session_A", guess="", reason="?", summary="1일차")
    resolve(seeded, i, accept=False)
    move_session(seeded, "session_A", w)
    assert [e["summary"] for e in seeded.works[w]["log"]] == ["1일차"]
    assert seeded.sessions["session_A"]["placement"] == "work"


def test_detach_modes(seeded):
    from chase.ledger import detach_session
    from chase.sessions import pending
    w = create_work(seeded, "제안서", "ALPHA")
    log_session(seeded, "session_A", "x", work_id=w)
    move_session(seeded, "session_A", w)
    detach_session(seeded, "session_A", "oneoff", project="베타")
    assert seeded.works[w]["log"] == [] and seeded.oneoffs[0]["project"] == "베타"
    assert (seeded.sessions["session_A"]["placement"], seeded.sessions["session_A"]["confirmed"]) == ("oneoff", False)
    detach_session(seeded, "session_A", "ignore")
    assert seeded.oneoffs == [] and seeded.sessions["session_A"]["placement"] == "ignored"
    assert "session_A" not in [s["id"] for s in pending(seeded)]
    detach_session(seeded, "session_A", "pending")                   # 제외를 되돌린다
    assert seeded.sessions["session_A"]["placement"] is None
    assert "session_A" in [s["id"] for s in pending(seeded)]
    with pytest.raises(ChaseError):
        detach_session(seeded, "session_A", "oneoff")                # 프로젝트 없음


def test_remove_manual_record(seeded):
    from chase.ledger import remove_manual
    w = create_work(seeded, "제안서", "ALPHA")
    log_manual(seeded, w, "2026-11-22", "전화 회의")
    log_manual(seeded, w, "2026-11-22", "자료 수령")
    log_session(seeded, "session_A", "x", work_id=w, date="2026-11-22")
    with pytest.raises(ChaseError):
        remove_manual(seeded, w, "2026-11-22")                       # 둘 중 무엇인지 모름
    remove_manual(seeded, w, "2026-11-22", find="전화")
    assert [e["summary"] for e in seeded.works[w]["log"]] == ["자료 수령", "x"]
    with pytest.raises(ChaseError):
        remove_manual(seeded, w, "2026-11-23")


def test_remove_relation_both_sides(seeded):
    from chase.ledger import remove_relation
    a = create_work(seeded, "A", "ALPHA")
    b = create_work(seeded, "B", "ALPHA")
    add_relation(seeded, a, b, "선행")
    remove_relation(seeded, b, a)
    assert seeded.works[a]["related"] == [] and seeded.works[b]["related"] == []
    with pytest.raises(ChaseError):
        remove_relation(seeded, a, b)


def test_edit_project(seeded):
    from chase.ledger import edit_project
    edit_project(seeded, "alpha", name="알파 새 이름", add_alias="A1", add_vault_path="02_Areas/알파", hidden=True)
    p = seeded.project("A1")
    assert (p["key"], p["name"], p["hidden"]) == ("ALPHA", "알파 새 이름", True) and "02_Areas/알파" in p["vault_paths"]
    with pytest.raises(ChaseError):
        edit_project(seeded, "ALPHA", add_alias="베타")              # 다른 프로젝트 이름과 겹침
