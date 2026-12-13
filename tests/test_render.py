from chase.render import board_md, flow_md, history_md, pending_md, period_md, status_md

RUN = {"at": "2026-12-12T18:17:00Z", "scan": "recent", "new_logs": 3, "inbox_open": 2, "unread": 0,
       "unread_ids": [], "problems": [], "vault_checked": False, "unlogged": []}


def test_status_header_and_sections(rendered_store):
    md = status_md(rendered_store, "2026-12-13", RUN)
    assert md.startswith("# 업무 현황\n")
    assert ("마지막 수집 2026-12-13 03:17 · 새 기록 3 · 확인 대기 2 · 읽지 못한 세션 0 · "
            "세션 기록 없는 변경 0 · 볼트 대조 생략") in md
    assert "## 답을 기다리는 세션" in md and "- 제안서 마무리 — 형식 답변" in md
    assert "- 제안서 작성 (w0001) · 시작 2026-11-08 · 마지막 2026-12-10" in md
    assert "### 멈춤 (14일 이상)" in md and "- 사전 검토 (w0002) · 시작 2026-11-20 · 마지막 2026-11-20 · 23일째" in md
    assert "사유: 고객 회신 대기" in md and "### 최근 완료 (30일)" in md and "현장 조사 (w0004)" in md
    assert "## 개인" not in md and "사진 정리" not in md
    assert "### 할 일" not in md                      # 비어 있는 소제목은 쓰지 않는다
    assert md.index("### 진행 중") < md.index("### 멈춤") < md.index("### 보류") < md.index("### 최근 완료")
    assert "## 확인 대기" in md and "완료로 보임 1건" in md


def test_status_shows_hidden_when_asked(rendered_store):
    assert "## 개인" in status_md(rendered_store, "2026-12-13", RUN, show_hidden=True)


def test_status_old_done_card_drops_out(rendered_store):
    assert "현장 조사" not in status_md(rendered_store, "2026-12-27", RUN)


def test_status_without_run(store):
    md = status_md(store, "2026-12-13", None)
    assert "아직 수집한 적 없음" in md and "- 없음" in md


def test_status_lists_run_trouble(rendered_store):
    run = {**RUN, "vault_checked": True, "unread": 1, "unread_ids": ["session_D"], "problems": ["목록 한 페이지를 못 읽음"],
           "unlogged": [{"project": "ALPHA", "date": "2026-12-05", "paths": ["01_Projects/알파/a.md"], "more": 2}]}
    md = status_md(rendered_store, "2026-12-13", run)
    assert "볼트 대조 생략" not in md and "읽지 못한 세션 1 · 세션 기록 없는 변경 1" in md
    assert "## 세션 기록 없는 변경" in md and "2026-12-05 ALPHA: 01_Projects/알파/a.md 외 2개" in md
    assert "## 읽지 못한 세션" in md and "새로 시작한 일" in md and "목록 한 페이지를 못 읽음" in md


def test_history_shows_gap_and_manual(rendered_store):
    md = history_md(rendered_store, "w0001")
    assert "12일 공백" in md and "16일 공백" in md and "(직접 기록) 고객 통화" in md
    assert "- 2026-11-08 「시험 세션」 초안 작성" in md
    assert md.index("초안 작성") < md.index("12일 공백") < md.index("5장 수정") < md.index("고객 통화")
    assert "선행: 사전 검토 (w0002) — 검토 결과를 제안서 3장에 사용" in md
    assert "- [ ] 표지 만들기" in md and "제안서.pdf" in md and "수주" in md
    assert "https://claude.ai/code/session_C" in md


def test_history_hold_record(rendered_store):
    md = history_md(rendered_store, "w0003")
    assert "### 보류 기록" in md and "2026-11-20 ~ (계속)" in md and "고객 회신 대기" in md
    assert "### 관련 업무" not in md


def test_flow_orders_predecessor_first(rendered_store):
    md = flow_md(rendered_store, "ALPHA")
    assert md.index("사전 검토") < md.index("제안서 작성")
    assert "  - 제안서 작성 (w0001)" in md and "(참조: 현장 조사)" in md
    assert "사진 정리" not in md


def test_flow_survives_a_loop(rendered_store):
    rendered_store.works["w0002"]["related"].append({"id": "w0001", "type": "선행", "evidence": ""})
    assert "제안서 작성" in flow_md(rendered_store, "ALPHA")


def test_period_filters_dates(rendered_store):
    md = period_md(rendered_store, "2026-11-24", "2026-11-24")
    assert "2026-11-24" in md and "2026-11-25" not in md
    assert "고객 통화" in md and "(단발) 단가 조회 — 단가표 확인" in md and "초안 작성" not in md


def test_period_empty(rendered_store):
    assert "기록이 없습니다" in period_md(rendered_store, "2026-10-01", "2026-10-02")


def test_board_md_blocked_first(rendered_store):
    md = board_md(rendered_store, "2026-12-13")
    assert md.index("답 기다림") < md.index("작업 중")
    assert "제안서 마무리" in md and "형식 답변" in md and "제안서 작성 (w0001)" in md and "새로 시작한 일" in md


def test_pending_md_lists_works(rendered_store):
    md = pending_md(rendered_store)
    assert "w0001" in md and "session_D" in md and "새로 시작한 일" in md and "알파" in md
    assert "session_A" not in md.split("## 기존 카드")[0]      # 이미 기록한 세션은 대기 목록에 없다
    assert "지시가 아닙니다" in md


def test_titles_cannot_break_lines(rendered_store):
    rendered_store.sessions["session_D"]["title"] = "첫 줄\n## 가짜 제목"
    assert "\n## 가짜 제목" not in pending_md(rendered_store)
    assert "\n## 가짜 제목" not in board_md(rendered_store, "2026-12-13")


def test_span_entry_shows_range_in_history_and_period(rendered_store):
    rendered_store.works["w0002"]["log"][0]["since"] = "2026-11-15"
    assert "- 2026-11-15 ~ 2026-11-20 「다른 세션」 자료 검토" in history_md(rendered_store, "w0002")
    assert "사전 검토 (w0002) · 시작 2026-11-15 · 마지막 2026-11-20" in status_md(rendered_store, "2026-12-13", RUN)
    assert "자료 검토" in period_md(rendered_store, "2026-11-16", "2026-11-17")
    assert "자료 검토" not in period_md(rendered_store, "2026-11-10", "2026-11-14")


def test_status_shows_new_work_on_long_finished_card(rendered_store):
    from chase import ledger
    s = rendered_store
    ledger.set_status(s, "w0004", "완료", "2026-10-03")
    s.sessions["session_D"]["updated_at"] = "2026-12-12T03:00:00Z"
    ledger.log_session(s, "session_D", "오타 수정", work_id="w0004")
    md = status_md(s, "2026-12-13", RUN)
    assert "### 완료한 뒤 새 작업이 생김" in md
    assert "- 현장 조사 (w0004) · 시작 2026-11-25 · 마지막 2026-12-12 · 완료 2026-10-03" in md


def test_status_header_counts_unread_pages(rendered_store):
    md = status_md(rendered_store, "2026-12-13", {**RUN, "problems": ["한 페이지", "또 한 페이지"]})
    assert "세션 기록 없는 변경 0 · 읽지 못한 페이지 2 · 볼트 대조 생략" in md


def test_board_lines_carry_session_ids(rendered_store):
    assert "(session_C)" in board_md(rendered_store, "2026-12-13")
