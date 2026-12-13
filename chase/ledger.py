"""업무 카드와 장부를 바꾸는 모든 작업.

여기 함수들은 store(메모리)만 바꾼다. 파일 저장은 명령 끝에서 한 번만 한다.
그래서 중간에 오류가 나면 파일은 하나도 바뀌지 않는다.
"""
from __future__ import annotations

from datetime import date as _date

from .sessions import mark_collected
from .store import STATUSES, ChaseError
from .timeutil import days_between, kst_date, today_kst

REL_PAIR = {"선행": "후속", "후속": "선행", "참조": "참조"}
START_STATUSES = ("할 일", "진행 중")


# ---- 작은 도우미 ----
def _day(value: str) -> str:
    try:
        return _date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ChaseError(f"날짜는 2026-11-24 같은 모양이어야 합니다: '{value}'") from None


def _text(value: str, what: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ChaseError(f"{what}이(가) 비어 있습니다.")
    return value


def _session_day(session: dict, date: str | None) -> str:
    """기록할 날짜: 알려 준 날짜, 없으면 세션이 마지막으로 움직인 한국 날짜."""
    if date:
        return _day(date)
    try:
        return kst_date(session["updated_at"])
    except (ValueError, TypeError, AttributeError, KeyError):
        raise ChaseError(f"'{session.get('title')}' 세션에는 움직인 시각이 없어 날짜를 알 수 없습니다. "
                         "--date 로 날짜를 알려 주세요.") from None


def _sort_log(work: dict) -> None:
    work["log"].sort(key=lambda e: e["date"])  # 같은 날짜끼리는 넣은 순서 유지


def _span_start(session: dict, day: str) -> str | None:
    """이 기록이 덮는 기간의 첫날. 하루짜리 기록이면 None.

    처음 보는 세션은 시작한 날부터, 수집이 며칠 빠진 뒤라면 마지막으로 기록한 날부터
    지금까지 한 일이 한 줄에 묶인다. 그 사실을 감추지 않고 기간으로 적어 둔다.
    """
    last = session.get("collected_updated_at")
    if last:
        start = kst_date(last)
        if session.get("quiet_until"):   # 그 뒤의 수집에서 "그대로"였던 것을 봤다면 그날까지는 쉰 것이다
            start = max(start, kst_date(session["quiet_until"]))
        return start if days_between(start, day) >= 2 else None
    try:
        start = kst_date(session["created_at"])
    except (ValueError, TypeError, AttributeError, KeyError):
        return None
    return start if start < day else None


def _put_session_entry(work: dict, session_id: str, title: str, day: str, summary: str,
                       since: str | None = None) -> None:
    entry = {"date": day, "session_id": session_id, "session_title": title, "source": "session", "summary": summary}
    for i, e in enumerate(work["log"]):
        if e.get("session_id") == session_id and e["date"] == day:
            since = since or e.get("since")     # 같은 날 다시 기록해도 기간의 첫날은 남긴다
            if since:
                entry["since"] = since
            work["log"][i] = entry
            return
    if since:
        entry["since"] = since
    work["log"].append(entry)
    _sort_log(work)


def _close(item: dict, accepted: bool, today: str | None = None) -> None:
    item.update(open=False, accepted=accepted, resolved=today or today_kst())


def _open_item(store, kind: str, **match):
    for item in store.inbox:
        if item["open"] and item["kind"] == kind and all(item.get(k) == v for k, v in match.items()):
            return item
    return None


def _take(store, session_id: str) -> list[dict]:
    """이 세션의 기록을 카드·단발·확인 대기 어디에 있든 모두 꺼낸다(꺼낸 곳에서는 지운다)."""
    title = store.sessions[session_id]["title"]
    out: list[dict] = []
    for work in store.works.values():
        mine = [e for e in work["log"] if e.get("session_id") == session_id]
        if mine:
            work["log"] = [e for e in work["log"] if e.get("session_id") != session_id]
            out += [{"date": e["date"], "summary": e["summary"], "session_title": e["session_title"],
                     "since": e.get("since")} for e in mine]
    out += [{"date": o["date"], "summary": o["summary"], "session_title": o["title"]}
            for o in store.oneoffs if o["session_id"] == session_id]
    store.oneoffs[:] = [o for o in store.oneoffs if o["session_id"] != session_id]
    for item in store.inbox:
        if item["open"] and item["kind"] == "classify" and item["session_id"] == session_id:
            out += [{"date": e["date"], "summary": e["summary"], "session_title": title,
                     "since": e.get("since")} for e in item["entries"]]
            _close(item, True)
    if store.sessions[session_id].get("placement") == "ignored":
        # "업무 아님"으로 거절했던 세션을 다시 살릴 때: 거절된 항목에 남아 있던 기록을 되찾는다
        for item in reversed(store.inbox):
            if item["kind"] == "classify" and item["session_id"] == session_id and item.get("accepted") is False:
                out += [{"date": e["date"], "summary": e["summary"], "session_title": title,
                         "since": e.get("since")} for e in item.get("entries", [])]
                item["entries"] = []
                break
    return sorted(out, key=lambda e: e["date"])


def _attach(store, session: dict, work: dict, entries: list[dict]) -> None:
    for e in entries:
        _put_session_entry(work, session["id"], e["session_title"], e["date"], e["summary"], e.get("since"))
    session.update(placement="work", work_id=work["id"])


# ---- 프로젝트 ----
def add_project(store, key: str, name: str, aliases=(), vault_paths=(), hidden: bool = False) -> None:
    key, name = _text(key, "프로젝트 이름(key)"), _text(name, "프로젝트 설명 이름")
    aliases = [a.strip() for a in aliases if a and a.strip()]
    taken = {n.casefold() for p in store.projects for n in (p["key"], p.get("name", ""), *p.get("aliases", [])) if n}
    clash = [n for n in (key, name, *aliases) if n.casefold() in taken]
    if clash:
        raise ChaseError(f"이미 쓰이고 있는 프로젝트 이름입니다: {', '.join(clash)}")
    store.projects.append({"key": key, "name": name, "aliases": aliases,
                           "vault_paths": [v.strip().rstrip("/") for v in vault_paths if v and v.strip()],
                           "hidden": bool(hidden)})


def edit_project(store, key: str, name=None, add_alias=None, add_vault_path=None, hidden=None) -> None:
    p = store.project(key)
    others = {n.casefold() for q in store.projects if q is not p
              for n in (q["key"], q.get("name", ""), *q.get("aliases", [])) if n}
    clash = [n for n in (name, add_alias) if n and n.strip().casefold() in others]
    if clash:
        raise ChaseError(f"다른 프로젝트가 쓰고 있는 이름입니다: {', '.join(clash)}")
    if name is not None:
        p["name"] = _text(name, "프로젝트 설명 이름")
    if add_alias is not None and _text(add_alias, "다른 이름") not in p.setdefault("aliases", []):
        p["aliases"].append(add_alias.strip())
    if add_vault_path is not None:
        path = _text(add_vault_path, "볼트 경로").rstrip("/")
        if path not in p.setdefault("vault_paths", []):
            p["vault_paths"].append(path)
    if hidden is not None:
        p["hidden"] = bool(hidden)


def add_vault_exclude_author(store, name: str) -> None:
    """볼트 대조에서 뺄 커밋 작성자(자동 기록 봇 등)."""
    authors = store.meta.setdefault("vault_exclude_authors", [])
    if _text(name, "작성자 이름") not in authors:
        authors.append(name.strip())


# ---- 카드 ----
def create_work(store, title: str, project: str, status: str = "진행 중", today: str | None = None) -> str:
    title = _text(title, "업무 제목")
    key = store.project(project)["key"]
    if status not in START_STATUSES:
        raise ChaseError(f"새 카드의 상태는 {' / '.join(START_STATUSES)} 중 하나여야 합니다: '{status}' "
                         "(보류·완료는 만든 뒤 set-status로 바꾸세요)")
    for w in store.works.values():
        if w["project"] == key and w["title"].casefold() == title.casefold():
            raise ChaseError(f"'{key}' 프로젝트에 같은 제목의 카드가 이미 있습니다: {w['id']} {w['title']}")
    wid = store.next_id("w")
    store.works[wid] = {
        "id": wid, "title": title, "project": key, "status": status,
        "created": _day(today) if today else today_kst(), "completed": None,
        "holds": [], "related": [], "vault_paths": [], "purpose": "", "deliverables": [],
        "todos": [], "notes": "", "log": [],
    }
    return wid


def edit_work(store, work_id: str, *, title=None, project=None, purpose=None, notes=None,
              add_todo=None, done_todo=None, add_deliverable=None, add_vault_path=None) -> None:
    w = store.work(work_id)
    new_project = store.project(project)["key"] if project is not None else None
    if done_todo is not None:
        hit = [t for t in w["todos"] if t["text"] == done_todo.strip()]
        if not hit:
            have = ", ".join(f"'{t['text']}'" for t in w["todos"]) or "(없음)"
            raise ChaseError(f"'{done_todo}' 할 일을 찾을 수 없습니다. 이 카드의 할 일: {have}")
    if title is not None:
        w["title"] = _text(title, "업무 제목")
    if new_project is not None:
        w["project"] = new_project
    if purpose is not None:
        w["purpose"] = purpose.strip()
    if notes is not None:
        w["notes"] = notes.strip()
    if add_todo is not None:
        text = _text(add_todo, "할 일")
        if all(t["text"] != text for t in w["todos"]):
            w["todos"].append({"text": text, "done": False})
    if done_todo is not None:
        for t in hit:
            t["done"] = True
    for value, field in ((add_deliverable, "deliverables"), (add_vault_path, "vault_paths")):
        if value is not None:
            value = _text(value, "값")
            if value not in w[field]:
                w[field].append(value)


def set_status(store, work_id: str, status: str, date: str, reason: str = "") -> None:
    w = store.work(work_id)
    if status not in STATUSES:
        raise ChaseError(f"상태는 {' / '.join(STATUSES)} 중 하나여야 합니다: '{status}'")
    day = _day(date)
    reason = (reason or "").strip()
    if status == "보류" and not reason:
        raise ChaseError("보류에는 사유가 필요합니다 (--reason).")
    open_hold = next((h for h in w["holds"] if h["to"] is None), None)
    if status == "보류":
        if open_hold:
            open_hold["reason"] = reason
        else:
            w["holds"].append({"from": day, "to": None, "reason": reason})
    elif open_hold:
        open_hold["to"] = day
    w["status"] = status
    w["completed"] = day if status == "완료" else None
    if status == "완료":
        for item in store.inbox:
            if item["open"] and item["kind"] == "done" and item["work_id"] == work_id:
                _close(item, True, day)


def add_relation(store, a: str, b: str, rel_type: str, evidence: str = "") -> None:
    wa, wb = store.work(a), store.work(b)
    if rel_type not in REL_PAIR:
        raise ChaseError(f"관계는 {' / '.join(REL_PAIR)} 중 하나여야 합니다: '{rel_type}'")
    if a == b:
        raise ChaseError("같은 카드끼리는 관계를 만들 수 없습니다.")
    evidence = (evidence or "").strip()
    for work, other, kind in ((wa, b, rel_type), (wb, a, REL_PAIR[rel_type])):
        if not any(r["id"] == other and r["type"] == kind for r in work["related"]):
            work["related"].append({"id": other, "type": kind, "evidence": evidence})


def remove_relation(store, a: str, b: str) -> None:
    wa, wb = store.work(a), store.work(b)
    if not any(r["id"] == b for r in wa["related"]) and not any(r["id"] == a for r in wb["related"]):
        raise ChaseError(f"{a} 와 {b} 사이에는 등록된 관계가 없습니다.")
    wa["related"] = [r for r in wa["related"] if r["id"] != b]
    wb["related"] = [r for r in wb["related"] if r["id"] != a]


# ---- 기록 ----
def log_session(store, session_id: str, summary: str, work_id: str | None = None,
                date: str | None = None, confirm: bool = False) -> None:
    s = store.session(session_id)
    summary = _text(summary, "요약")
    target = work_id or s.get("work_id")
    if not target:
        raise ChaseError(f"'{session_id}' 세션은 아직 카드가 없습니다. 어느 카드에 기록할지 --work 로 알려 주세요.")
    w = store.work(target)
    if not confirm:
        if s.get("confirmed") and s.get("work_id") and s["work_id"] != target:
            raise ChaseError(f"'{s['title']}' 세션은 사용자가 {s['work_id']} 카드로 확인한 세션입니다. "
                             "자동 수집은 이 분류를 바꿀 수 없습니다.")
        if s.get("placement") == "inbox":
            raise ChaseError(f"'{s['title']}' 세션은 확인 대기 중입니다. inbox-classify로 기록을 더하거나, "
                             "사용자가 확인한 뒤 resolve 하세요.")
    day = _session_day(s, date)
    since = None if date else _span_start(s, day)
    _attach(store, s, w, _take(store, session_id))
    _put_session_entry(w, session_id, s["title"], day, summary, since)
    if confirm:
        s["confirmed"] = True
    if w["status"] == "할 일":
        w["status"] = "진행 중"
    mark_collected(store, session_id)


def log_manual(store, work_id: str, date: str, summary: str) -> None:
    w = store.work(work_id)
    w["log"].append({"date": _day(date), "session_id": None, "session_title": "", "source": "manual",
                     "summary": _text(summary, "요약")})
    _sort_log(w)


def remove_manual(store, work_id: str, date: str, find: str | None = None) -> None:
    """잘못 넣은 직접 기록을 지운다. 세션 기록은 지우지 않는다(세션을 옮기거나 떼어 낸다)."""
    w = store.work(work_id)
    day = _day(date)
    want = (find or "").strip()
    hit = [e for e in w["log"] if e["source"] == "manual" and e["date"] == day and want in e["summary"]]
    if len(hit) != 1:
        have = "; ".join(f"{e['date']} {e['summary']}" for e in w["log"] if e["source"] == "manual") or "(없음)"
        why = "지울 직접 기록을 찾지 못했습니다" if not hit else "그 날짜에 맞는 직접 기록이 여러 개입니다(--find 로 낱말을 알려 주세요)"
        raise ChaseError(f"{why}. 이 카드의 직접 기록: {have}")
    w["log"].remove(hit[0])


def detach_session(store, session_id: str, mode: str, project: str | None = None) -> None:
    """세션을 지금 자리에서 떼어 낸다. mode: oneoff(단발 작업으로) / ignore(업무 아님) / pending(다시 분류)."""
    s = store.session(session_id)
    if mode not in ("oneoff", "ignore", "pending"):
        raise ChaseError(f"알 수 없는 방식입니다: '{mode}'")
    key = None
    if mode == "oneoff":
        if not project:
            raise ChaseError("단발 작업으로 옮기려면 프로젝트를 알려 주세요.")
        key = store.project(project)["key"]
    entries = _take(store, session_id)
    if mode == "oneoff":
        if not entries:
            raise ChaseError(f"'{s['title']}' 세션에는 옮길 기록이 없습니다.")
        store.oneoffs.extend({"project": key, "session_id": session_id, "date": e["date"],
                              "title": e["session_title"], "summary": e["summary"]} for e in entries)
        s.update(placement="oneoff", work_id=None, confirmed=False)
    elif mode == "ignore":
        s.update(placement="ignored", work_id=None, confirmed=False)
    else:
        s.update(placement=None, work_id=None, confirmed=False, collected_updated_at=None)


def log_oneoff(store, session_id: str, project: str, summary: str, date: str | None = None) -> None:
    s = store.session(session_id)
    key = store.project(project)["key"]
    summary = _text(summary, "요약")
    if s.get("placement") == "work":
        raise ChaseError(f"'{s['title']}' 세션은 이미 {s['work_id']} 카드에 연결돼 있습니다. `log`로 기록하세요.")
    day = _session_day(s, date)
    carried = _take(store, session_id)  # 단발·확인 대기에 있던 다른 날 기록
    rows = {e["date"]: {"project": key, "session_id": session_id, "date": e["date"],
                        "title": e["session_title"], "summary": e["summary"]} for e in carried}
    rows[day] = {"project": key, "session_id": session_id, "date": day, "title": s["title"], "summary": summary}
    store.oneoffs.extend(rows[d] for d in sorted(rows))
    s.update(placement="oneoff", work_id=None)
    mark_collected(store, session_id)


def promote_oneoffs(store, session_ids: list[str], title: str, project: str) -> str:
    missing = [sid for sid in session_ids if not any(o["session_id"] == sid for o in store.oneoffs)]
    if not session_ids or missing:
        raise ChaseError("단발 기록에 없는 세션입니다: " + (", ".join(missing) or "(세션을 하나 이상 주세요)"))
    wid = create_work(store, title, project)
    w = store.works[wid]
    for sid in session_ids:
        s = store.session(sid)
        _attach(store, s, w, _take(store, sid))
        s["confirmed"] = True
    w["created"] = w["log"][0]["date"]
    return wid


def move_session(store, session_id: str, work_id: str) -> None:
    s = store.session(session_id)
    w = store.work(work_id)
    _attach(store, s, w, _take(store, session_id))
    s["confirmed"] = True


def merge_works(store, src_id: str, dst_id: str) -> None:
    src, dst = store.work(src_id), store.work(dst_id)
    if src_id == dst_id:
        raise ChaseError("같은 카드끼리는 합칠 수 없습니다.")
    keys = {(e["session_id"], e["date"]) for e in dst["log"] if e.get("session_id")}
    dst["log"] += [e for e in src["log"] if not e.get("session_id") or (e["session_id"], e["date"]) not in keys]
    _sort_log(dst)
    for work in store.works.values():        # src를 가리키던 관계를 dst로
        if work is src:
            continue
        seen, kept = set(), []
        for r in work["related"]:
            rid = dst_id if r["id"] == src_id else r["id"]
            if rid == work["id"] or (rid, r["type"]) in seen:
                continue
            seen.add((rid, r["type"]))
            kept.append({**r, "id": rid})
        work["related"] = kept
    for r in src["related"]:
        if r["id"] != dst_id and not any(x["id"] == r["id"] and x["type"] == r["type"] for x in dst["related"]):
            dst["related"].append(dict(r))
    for field in ("vault_paths", "deliverables"):
        dst[field] += [v for v in src[field] if v not in dst[field]]
    dst["todos"] += [t for t in src["todos"] if all(t["text"] != x["text"] for x in dst["todos"])]
    dst["holds"] = sorted(dst["holds"] + src["holds"], key=lambda h: h["from"])
    dst["purpose"] = dst["purpose"] or src["purpose"]
    dst["notes"] = "\n".join(x for x in (dst["notes"], src["notes"]) if x)
    dst["created"] = min(dst["created"], src["created"])
    for s in store.sessions.values():
        if s.get("work_id") == src_id:
            s["work_id"] = dst_id
    for item in store.inbox:
        if not item["open"]:
            continue
        if item["kind"] == "done" and item["work_id"] == src_id:
            _close(item, False)
        elif item["kind"] == "classify" and item.get("guess") == src_id:
            item["guess"] = dst_id
        elif item["kind"] == "relation" and src_id in (item["a"], item["b"]):
            item["a"], item["b"] = (dst_id if x == src_id else x for x in (item["a"], item["b"]))
            if item["a"] == item["b"]:
                _close(item, False)
    del store.works[src_id]


# ---- 확인 대기 ----
def inbox_classify(store, session_id: str, guess: str, reason: str, summary: str, date: str | None = None) -> str:
    s = store.session(session_id)
    summary = _text(summary, "요약")
    if s.get("placement") == "work":
        raise ChaseError(f"'{s['title']}' 세션은 이미 {s['work_id']} 카드에 연결돼 있습니다. `log`로 기록하세요.")
    day = _session_day(s, date)
    since = None if date else _span_start(s, day)
    item = _open_item(store, "classify", session_id=session_id)
    entries = {e["date"]: dict(e) for e in (item["entries"] if item else [])}
    if s.get("placement") == "oneoff":
        entries.update({e["date"]: {"date": e["date"], "summary": e["summary"]} for e in _take(store, session_id)})
    since = since or entries.get(day, {}).get("since")
    entries[day] = {"date": day, "summary": summary, **({"since": since} if since else {})}
    if item is None:
        item = {"id": store.next_id("i"), "kind": "classify", "open": True, "session_id": session_id}
        store.inbox.append(item)
    item.update(guess=(guess or "").strip(), reason=(reason or "").strip(),
                entries=[entries[d] for d in sorted(entries)])
    s.update(placement="inbox", work_id=None)
    mark_collected(store, session_id)
    return item["id"]


def inbox_relation(store, a: str, b: str, rel_type: str, evidence: str) -> str:
    store.work(a), store.work(b)
    if rel_type not in REL_PAIR:
        raise ChaseError(f"관계는 {' / '.join(REL_PAIR)} 중 하나여야 합니다: '{rel_type}'")
    if a == b:
        raise ChaseError("같은 카드끼리는 관계를 만들 수 없습니다.")
    same = {(a, b, rel_type), (b, a, REL_PAIR[rel_type])}
    for item in store.inbox:   # 이미 물어본 관계(답이 끝난 것 포함)는 다시 올리지 않는다
        if item["kind"] == "relation" and (item["a"], item["b"], item["type"]) in same:
            return item["id"]
    item = {"id": store.next_id("i"), "kind": "relation", "open": True, "a": a, "b": b,
            "type": rel_type, "evidence": (evidence or "").strip()}
    store.inbox.append(item)
    return item["id"]


def inbox_done(store, work_id: str) -> str:
    w = store.work(work_id)
    if w["status"] == "완료":
        raise ChaseError(f"{work_id} 카드는 이미 완료 상태입니다.")
    item = _open_item(store, "done", work_id=work_id)
    if item:
        return item["id"]
    last = w["log"][-1]["date"] if w["log"] else w["created"]
    for old in reversed(store.inbox):   # "아직 안 끝났다"고 답한 뒤 새 작업이 없으면 다시 묻지 않는다
        if old["kind"] == "done" and old["work_id"] == work_id and old.get("accepted") is False \
                and last <= old.get("resolved", ""):
            return old["id"]
    item = {"id": store.next_id("i"), "kind": "done", "open": True, "work_id": work_id}
    store.inbox.append(item)
    return item["id"]


def resolve(store, item_id: str, accept: bool, work_id: str | None = None, today: str | None = None) -> None:
    item = next((x for x in store.inbox if x["id"] == item_id), None)
    if item is None or not item["open"]:
        open_ids = ", ".join(x["id"] for x in store.inbox if x["open"]) or "(없음)"
        state = "이미 처리된 항목입니다" if item else "확인 대기에 없는 항목입니다"
        raise ChaseError(f"'{item_id}': {state}. 열려 있는 항목: {open_ids}")
    today = _day(today) if today else today_kst()
    if item["kind"] == "classify":
        s = store.session(item["session_id"])
        if accept:
            if not work_id:
                raise ChaseError("어느 카드에 넣을지 --work 로 알려 주세요.")
            w = store.work(work_id)
            _attach(store, s, w, _take(store, s["id"]))   # _take가 이 항목을 닫는다
            s["confirmed"] = True
            if w["status"] == "할 일":
                w["status"] = "진행 중"
        else:
            s.update(placement="ignored", work_id=None)
    elif item["kind"] == "relation" and accept:
        add_relation(store, item["a"], item["b"], item["type"], item.get("evidence", ""))
    elif item["kind"] == "done" and accept:
        set_status(store, item["work_id"], "완료", today)
    _close(item, accept, today)
