"""python -m chase <명령> — 장부를 읽고 바꾸는 유일한 통로."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import guard, ingest, ledger, render, sessions, timeline, vaultcheck
from .store import ChaseError, Store
from .timeutil import kst_date, now_iso, parse_iso, today_kst

INGEST_MAX_AGE_HOURS = 12
VAULT_SINCE_DAYS = 14


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ChaseError(f"명령을 이해하지 못했습니다 ({message}). `python -m chase -h`로 사용법을 확인하세요.")


# ---- 실행 기록 파일 ----
def _runs(root: Path) -> Path:
    return root / "data" / "runs"


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _fresh(stamp: str | None, hours: float) -> bool:
    """stamp(UTC ISO)가 지금으로부터 hours 시간 안쪽인가."""
    try:
        return datetime.now(timezone.utc) - parse_iso(stamp) <= timedelta(hours=hours)
    except (ValueError, TypeError, AttributeError):
        return False


def _fingerprints(store) -> list[str]:
    rows = [f"{w['id']}|{e.get('session_id')}|{e['date']}|{e['summary']}" for w in store.works.values() for e in w["log"]]
    rows += [f"oneoff|{o['session_id']}|{o['date']}|{o['summary']}" for o in store.oneoffs]
    return sorted(hashlib.sha1(r.encode("utf-8")).hexdigest()[:16] for r in rows)


def _last_run(root: Path) -> dict | None:
    files = sorted(f for f in _runs(root).glob("*.json") if not f.name.startswith("_"))
    return _read_json(files[-1], None) if files else None


def _write_status(root: Path, store, today: str) -> str:
    md = render.status_md(store, today, _last_run(root))
    tmp = root / "STATUS.md.tmp"
    tmp.write_text(md, encoding="utf-8")
    tmp.replace(root / "STATUS.md")
    return md


def _origin_url(root: Path) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True, text=True)
    except OSError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


# ---- 명령 (돌려주는 값: 종료 코드) ----
def c_scan_plan(store, a, today, root):
    plan = sessions.scan_plan(store, today)
    last = store.meta.get("last_full_scan") or "없음"
    if plan["mode"] == "full":
        print(f"full — 세션 목록을 끝까지 읽으세요 (마지막 전체 훑기: {last})")
    else:
        print(f"recent {plan['recent_days']} — 최근 {plan['recent_days']}일 안에 움직인 세션까지만 읽으세요 (마지막 전체 훑기: {last})")
    return 0


def c_ingest(store, a, today, root):
    transcript = Path(a.transcript) if a.transcript else ingest.find_transcript()
    if not transcript.is_file():
        raise ChaseError(f"대화 기록 파일이 없습니다: {transcript}")
    since = (datetime.now(timezone.utc) - timedelta(hours=a.max_age_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    raws, problems = ingest.extract_session_pages(transcript, since=since)
    cur_path = _runs(root) / "_current.json"
    cur = _read_json(cur_path, None)
    if not cur or not _fresh(cur.get("started"), a.max_age_hours):   # 끝맺지 못한 지난 수집의 흔적은 버린다
        cur = {"started": now_iso(), "entries": _fingerprints(store)}
    records = []
    for r in raws:
        try:
            records.append(ingest.normalize(r))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            problems.append(f"세션 한 건의 모양이 이상해 건너뛰었습니다 ({str(r.get('id'))[:40]}): {e}")
    cur["problems"] = problems     # ingest는 매번 이번 수집의 목록 전체를 다시 읽으므로 그대로 바꿔 쓴다
    counts = sessions.upsert(store, records, now_iso(), last_run_at=(_last_run(root) or {}).get("at"))
    store.save()
    _write_json(cur_path, cur)
    print(f"새 세션 {counts['new']} · 바뀐 세션 {counts['changed']} · 읽지 못한 페이지 {len(problems)}"
          f" (목록에서 읽은 세션 {len({r['id'] for r in raws})}개, 처리 대기 {len(sessions.pending(store))}개)")
    for p in problems:
        print(f"- {p}")
    if not raws and not problems:
        print("- 세션 목록 도구 결과를 찾지 못했습니다. list_sessions 도구를 이 세션에서 직접 부른 뒤 다시 실행하세요.")
        return 2
    return 2 if problems else 0


def c_pending(store, a, today, root):
    print(render.pending_md(store), end="")
    return 0


def c_new_work(store, a, today, root):
    if bool(a.session) != bool(a.summary):
        raise ChaseError("--session 과 --summary 는 함께 주어야 합니다.")
    wid = ledger.create_work(store, a.title, a.project, status=a.status, today=today)
    if a.session:
        ledger.log_session(store, a.session, a.summary, work_id=wid, date=a.date)
    print(f"{wid} 카드를 만들었습니다: {store.works[wid]['title']} [{store.works[wid]['project']}]")
    return 0


def c_log(store, a, today, root):
    ledger.log_session(store, a.session_id, a.summary, work_id=a.work, date=a.date)
    s = store.sessions[a.session_id]
    print(f"기록했습니다: {render._work_ref(store, s['work_id'])} ← 「{render._one(s['title'])}」")
    return 0


def c_oneoff(store, a, today, root):
    ledger.log_oneoff(store, a.session_id, a.project, a.summary, date=a.date)
    print("단발 작업으로 기록했습니다.")
    return 0


def c_inbox_classify(store, a, today, root):
    print(f"확인 대기에 올렸습니다: {ledger.inbox_classify(store, a.session_id, a.guess, a.reason, a.summary, date=a.date)}")
    return 0


def c_inbox_relation(store, a, today, root):
    iid = ledger.inbox_relation(store, a.a, a.b, a.type, a.evidence)
    item = next(x for x in store.inbox if x["id"] == iid)
    print(f"확인 대기에 올렸습니다: {iid}" if item["open"] else f"이미 답을 받은 관계입니다({iid}). 다시 올리지 않았습니다.")
    return 0


def c_inbox(store, a, today, root):
    print(render.inbox_md(store, today), end="")
    return 0


def c_resolve(store, a, today, root):
    for iid in a.item_ids:
        ledger.resolve(store, iid, accept=a.accept, work_id=a.work, today=today)
    print(f"{len(a.item_ids)}건을 {'받아들였습니다' if a.accept else '거절했습니다'}.")
    return 0


def c_move(store, a, today, root):
    ledger.move_session(store, a.session_id, a.work_id)
    print(f"옮겼습니다: 「{render._one(store.sessions[a.session_id]['title'])}」 → {render._work_ref(store, a.work_id)}")
    return 0


def c_merge(store, a, today, root):
    ledger.merge_works(store, a.src_id, a.dst_id)
    print(f"합쳤습니다: {a.src_id} → {render._work_ref(store, a.dst_id)}")
    return 0


def c_set_status(store, a, today, root):
    ledger.set_status(store, a.work_id, a.status, a.date or today, reason=a.reason)
    print(f"{render._work_ref(store, a.work_id)} → {a.status}")
    return 0


def c_relate(store, a, today, root):
    ledger.add_relation(store, a.a, a.b, a.type, a.evidence)
    print(f"{render._work_ref(store, a.a)} 의 {a.type} = {render._work_ref(store, a.b)}")
    return 0


def c_promote(store, a, today, root):
    wid = ledger.promote_oneoffs(store, a.session_ids, a.title, a.project)
    print(f"{wid} 카드를 만들고 단발 기록 {len(store.works[wid]['log'])}건을 옮겼습니다.")
    return 0


def c_edit(store, a, today, root):
    ledger.edit_work(store, a.work_id, title=a.title, project=a.project, purpose=a.purpose, notes=a.notes,
                     add_todo=a.add_todo, done_todo=a.done_todo, add_deliverable=a.add_deliverable,
                     add_vault_path=a.add_vault_path)
    print(f"고쳤습니다: {render._work_ref(store, a.work_id)}")
    return 0


def c_manual(store, a, today, root):
    ledger.log_manual(store, a.work_id, a.date or today, a.summary)
    print(f"직접 기록을 넣었습니다: {render._work_ref(store, a.work_id)}")
    return 0


def c_add_project(store, a, today, root):
    ledger.add_project(store, a.key, a.name, aliases=a.alias, vault_paths=a.vault_path, hidden=a.hidden)
    print(f"프로젝트를 추가했습니다: {a.key}")
    return 0


def c_edit_project(store, a, today, root):
    hidden = True if a.hide else (False if a.show else None)
    ledger.edit_project(store, a.key, name=a.name, add_alias=a.add_alias, add_vault_path=a.add_vault_path, hidden=hidden)
    print(f"프로젝트를 고쳤습니다: {store.project(a.key)['key']}")
    return 0


def c_vault_ignore_author(store, a, today, root):
    ledger.add_vault_exclude_author(store, a.name)
    print(f"볼트 대조에서 뺄 작성자: {', '.join(store.meta['vault_exclude_authors'])}")
    return 0


def c_remove_record(store, a, today, root):
    ledger.remove_manual(store, a.work_id, a.date, find=a.find)
    print(f"직접 기록 한 줄을 지웠습니다: {render._work_ref(store, a.work_id)}")
    return 0


def c_unrelate(store, a, today, root):
    ledger.remove_relation(store, a.a, a.b)
    print(f"관계를 지웠습니다: {render._work_ref(store, a.a)} ↔ {render._work_ref(store, a.b)}")
    return 0


def c_detach(store, a, today, root):
    mode = "oneoff" if a.oneoff else ("ignore" if a.ignore else "pending")
    ledger.detach_session(store, a.session_id, mode, project=a.oneoff)
    what = {"oneoff": "단발 작업으로 옮겼습니다", "ignore": "업무가 아닌 것으로 제외했습니다(앞으로 수집하지 않음)",
            "pending": "기록을 지웠고 다음 수집에서 다시 분류합니다"}[mode]
    print(f"「{render._one(store.sessions[a.session_id]['title'])}」 — {what}.")
    return 0


def c_sessions(store, a, today, root):
    print(render.sessions_md(store, a.find), end="")
    return 0


def c_works(store, a, today, root):
    key = store.project(a.project)["key"] if a.project else None
    want = (a.find or "").casefold()
    rows = [w for w in sorted(store.works.values(), key=lambda w: (w["project"], w["id"]))
            if (key is None or w["project"] == key) and want in w["title"].casefold()]
    for w in rows:
        print(f"- {w['id']} · {w['project']} · {w['status']} · {render._one(w['title'])}"
              f" · 마지막 {timeline.last_activity(w) or '기록 없음'}")
    if not rows:
        print("조건에 맞는 카드가 없습니다.")
    return 0


def c_history(store, a, today, root):
    print(render.history_md(store, a.work_id), end="")
    return 0


def c_flow(store, a, today, root):
    print(render.flow_md(store, a.project, show_hidden=a.all), end="")
    return 0


def c_period(store, a, today, root):
    d_from, d_to = ledger._day(a.date_from), ledger._day(a.date_to)
    if d_from > d_to:
        raise ChaseError("--from 이 --to 보다 늦습니다.")
    print(render.period_md(store, d_from, d_to, show_hidden=a.all), end="")
    return 0


def c_board(store, a, today, root):
    print(render.board_md(store, today), end="")
    return 0


def c_status(store, a, today, root):
    if a.all:
        print(render.status_md(store, today, _last_run(root), show_hidden=True), end="")
    else:
        print(_write_status(root, store, today), end="")
    return 0


def c_vault_check(store, a, today, root):
    since = ledger._day(a.since) if a.since else (date.fromisoformat(today) - timedelta(days=VAULT_SINCE_DAYS)).isoformat()
    changes = vaultcheck.vault_changes(Path(a.vault), since, exclude_authors=store.meta.get("vault_exclude_authors", []))
    _write_json(_runs(root) / "_vault.json", {"at": now_iso(), "since": since, "changes": [list(c) for c in changes]})
    print(f"볼트 변경 {len(changes)}건을 읽었습니다 ({since} 이후). 지금 기준으로 기록 없는 변경 "
          f"{len(vaultcheck.unlogged_changes(store, changes))}건 — finish-run이 최종 계산합니다.")
    return 0


def c_finish_run(store, a, today, root):
    for wid in timeline.done_candidates(store, today):
        ledger.inbox_done(store, wid)
    runs = _runs(root)
    cur = _read_json(runs / "_current.json", None)
    vault = _read_json(runs / "_vault.json", None)
    if vault and not _fresh(vault.get("at"), INGEST_MAX_AGE_HOURS):
        vault = None                      # 지난 수집 때 읽어 둔 볼트 이력은 쓰지 않는다
    left = sessions.pending(store)
    problems = cur["problems"] if cur else []
    before = set(cur["entries"]) if cur else None
    run = {
        "at": now_iso(), "scan": a.scan,
        "new_logs": sum(f not in before for f in _fingerprints(store)) if before is not None else 0,
        "inbox_open": sum(x["open"] for x in store.inbox),
        "unread": len(left), "unread_ids": [s["id"] for s in left],
        "problems": problems,
        "vault_checked": vault is not None,
        "unlogged": vaultcheck.unlogged_changes(store, [tuple(c) for c in vault["changes"]]) if vault else [],
    }
    if a.scan == "full" and not problems:     # 못 읽은 페이지가 있으면 "끝까지 훑었다"고 적지 않는다
        store.meta["last_full_scan"] = today
    store.save()
    _write_json(runs / f"{today}.json", run)
    _write_status(root, store, today)
    print(f"수집 마무리: 새 기록 {run['new_logs']} · 확인 대기 {run['inbox_open']} · 읽지 못한 세션 {run['unread']} · "
          f"세션 기록 없는 변경 {len(run['unlogged'])}"
          + (f" · 읽지 못한 페이지 {len(problems)}" if problems else "")
          + ("" if run["vault_checked"] else " · 볼트 대조 생략"))
    if left:
        print("아직 기록하지 않은 세션이 남아 있습니다:")
        for s in left:
            print(f"- {s['id']} 「{render._one(s['title'])}」")
    for p in problems:
        print(f"- 문제: {p}")
    if left or problems:
        return 2                          # 실행 중 자료(_current, _vault)는 남겨 둔다: 고친 뒤 다시 마무리할 수 있게
    for f in (runs / "_current.json", runs / "_vault.json"):
        f.unlink(missing_ok=True)
    return 0


def c_defer(store, a, today, root):
    before = ledger._day(a.before)
    hit = [s for s in sessions.pending(store) if s.get("updated_at") and kst_date(s["updated_at"]) < before]
    for s in hit:
        sessions.mark_collected(store, s["id"])
    print(f"{before} 이전에 멈춘 세션 {len(hit)}개를 나중(과거 이력 정리)으로 미뤘습니다.")
    return 0


def c_guard(store, a, today, root):
    if guard.is_private(_origin_url(root)):
        print("저장소가 비공개입니다. 장부를 커밋해도 됩니다.")
        return 0
    raise ChaseError("저장소가 공개 상태이거나 비공개인지 확인하지 못했습니다. data/ 와 STATUS.md 를 커밋하지 마세요. "
                     "GitHub 저장소 Settings → Danger Zone → Change visibility 에서 Private으로 바꾼 뒤 다시 실행하세요.")


# ---- 명령줄 정의 ----
def _parser() -> _Parser:
    p = _Parser(prog="python -m chase", description="업무 추적 장부")
    p.add_argument("--today", help="오늘 날짜를 바꿔서 실행(시험·과거 정리용). 기본은 한국 시간 오늘")
    sub = p.add_subparsers(dest="command", required=True, metavar="명령")

    def cmd(name, func, help_, save=False):
        sp = sub.add_parser(name, help=help_, description=help_)
        sp.set_defaults(func=func, save=save)
        return sp

    cmd("scan-plan", c_scan_plan, "이번 수집에서 세션 목록을 어디까지 읽을지 알려 준다")
    sp = cmd("ingest", c_ingest, "이 세션에서 부른 세션 목록 도구 결과를 읽어 색인에 반영한다")
    sp.add_argument("--transcript")
    sp.add_argument("--max-age-hours", type=float, default=INGEST_MAX_AGE_HOURS)
    cmd("pending", c_pending, "아직 기록하지 않은 세션과 기존 카드 목록")

    sp = cmd("new-work", c_new_work, "업무 카드를 만든다", save=True)
    sp.add_argument("--title", required=True)
    sp.add_argument("--project", required=True)
    sp.add_argument("--status", default="진행 중")
    sp.add_argument("--session")
    sp.add_argument("--summary")
    sp.add_argument("--date")

    sp = cmd("log", c_log, "세션이 그날 한 일을 카드에 기록한다", save=True)
    sp.add_argument("session_id")
    sp.add_argument("--summary", required=True)
    sp.add_argument("--work")
    sp.add_argument("--date")

    sp = cmd("oneoff", c_oneoff, "단발 세션을 프로젝트의 단발 작업으로 기록한다", save=True)
    sp.add_argument("session_id")
    sp.add_argument("--project", required=True)
    sp.add_argument("--summary", required=True)
    sp.add_argument("--date")

    sp = cmd("inbox-classify", c_inbox_classify, "어느 카드인지 확신이 없는 세션을 확인 대기에 올린다", save=True)
    sp.add_argument("session_id")
    sp.add_argument("--guess", default="")
    sp.add_argument("--reason", required=True)
    sp.add_argument("--summary", required=True)
    sp.add_argument("--date")

    sp = cmd("inbox-relation", c_inbox_relation, "업무 사이의 관계를 제안으로 올린다", save=True)
    sp.add_argument("a")
    sp.add_argument("b")
    sp.add_argument("--type", required=True)
    sp.add_argument("--evidence", required=True)

    cmd("inbox", c_inbox, "열려 있는 확인 대기 목록")
    sp = cmd("resolve", c_resolve, "확인 대기 항목을 받아들이거나 거절한다", save=True)
    sp.add_argument("item_ids", nargs="+")
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--accept", action="store_true")
    g.add_argument("--reject", action="store_true")
    sp.add_argument("--work")

    sp = cmd("move", c_move, "세션을 다른 카드로 옮긴다(사용자 확인으로 표시)", save=True)
    sp.add_argument("session_id")
    sp.add_argument("work_id")
    sp = cmd("merge", c_merge, "카드 둘을 하나로 합친다", save=True)
    sp.add_argument("src_id")
    sp.add_argument("dst_id")
    sp = cmd("set-status", c_set_status, "카드 상태를 바꾼다", save=True)
    sp.add_argument("work_id")
    sp.add_argument("status")
    sp.add_argument("--reason", default="")
    sp.add_argument("--date")
    sp = cmd("relate", c_relate, "카드 사이의 관계를 등록한다", save=True)
    sp.add_argument("a")
    sp.add_argument("b")
    sp.add_argument("--type", required=True)
    sp.add_argument("--evidence", default="")
    sp = cmd("promote", c_promote, "단발 작업들을 묶어 카드로 올린다", save=True)
    sp.add_argument("--title", required=True)
    sp.add_argument("--project", required=True)
    sp.add_argument("session_ids", nargs="+")
    sp = cmd("edit", c_edit, "카드 내용을 고친다", save=True)
    sp.add_argument("work_id")
    for opt in ("title", "project", "purpose", "notes", "add-todo", "done-todo", "add-deliverable", "add-vault-path"):
        sp.add_argument(f"--{opt}")
    sp = cmd("manual", c_manual, "세션 없이 한 일을 카드에 직접 기록한다", save=True)
    sp.add_argument("work_id")
    sp.add_argument("--summary", required=True)
    sp.add_argument("--date")
    sp = cmd("add-project", c_add_project, "프로젝트를 추가한다", save=True)
    sp.add_argument("--key", required=True)
    sp.add_argument("--name", required=True)
    sp.add_argument("--alias", action="append", default=[])
    sp.add_argument("--vault-path", action="append", default=[])
    sp.add_argument("--hidden", action="store_true")

    sp = cmd("edit-project", c_edit_project, "프로젝트의 설명 이름·다른 이름·볼트 폴더·숨김을 고친다", save=True)
    sp.add_argument("key")
    sp.add_argument("--name")
    sp.add_argument("--add-alias")
    sp.add_argument("--add-vault-path")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--hide", action="store_true")
    g.add_argument("--show", action="store_true")
    sp = cmd("vault-ignore-author", c_vault_ignore_author, "볼트 대조에서 뺄 커밋 작성자(자동 기록 봇)를 등록한다", save=True)
    sp.add_argument("name")
    sp = cmd("remove-record", c_remove_record, "잘못 넣은 직접 기록 한 줄을 지운다", save=True)
    sp.add_argument("work_id")
    sp.add_argument("--date", required=True)
    sp.add_argument("--find")
    sp = cmd("unrelate", c_unrelate, "두 카드 사이의 관계를 지운다", save=True)
    sp.add_argument("a")
    sp.add_argument("b")
    sp = cmd("detach", c_detach, "세션을 카드에서 떼어 낸다", save=True)
    sp.add_argument("session_id")
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--oneoff", metavar="프로젝트", help="기록을 그 프로젝트의 단발 작업으로 옮긴다")
    g.add_argument("--ignore", action="store_true", help="업무가 아님: 기록을 지우고 앞으로 수집하지 않는다")
    g.add_argument("--pending", action="store_true", help="기록을 지우고 다음 수집에서 다시 분류한다(제외를 되돌릴 때도)")

    sp = cmd("sessions", c_sessions, "세션 목록과 세션 id (제목의 낱말로 찾기)")
    sp.add_argument("--find")
    sp = cmd("works", c_works, "카드 목록")
    sp.add_argument("--find")
    sp.add_argument("--project")
    sp = cmd("history", c_history, "한 업무의 히스토리")
    sp.add_argument("work_id")
    sp = cmd("flow", c_flow, "업무 흐름(선행·후속 관계)")
    sp.add_argument("--project")
    sp.add_argument("--all", action="store_true", help="숨긴 프로젝트도 포함")
    sp = cmd("period", c_period, "기간 안에 한 일")
    sp.add_argument("--from", dest="date_from", required=True)
    sp.add_argument("--to", dest="date_to", required=True)
    sp.add_argument("--all", action="store_true", help="숨긴 프로젝트도 포함")
    cmd("board", c_board, "세션 현황")
    sp = cmd("status", c_status, "현황판(STATUS.md)을 다시 만들고 보여 준다")
    sp.add_argument("--all", action="store_true", help="숨긴 프로젝트도 포함해 보여 주기만 한다")
    sp = cmd("vault-check", c_vault_check, "볼트 변경 이력을 읽어 둔다(finish-run이 장부와 맞대어 본다)")
    sp.add_argument("--vault", required=True)
    sp.add_argument("--since")
    sp = cmd("finish-run", c_finish_run, "수집을 마무리한다: 완료로 보임 올리기, 실행 기록, 현황판")
    sp.add_argument("--scan", choices=("full", "recent"), default="recent")
    sp = cmd("defer", c_defer, "정한 날짜 이전에 멈춘 세션을 지금은 분류하지 않고 넘긴다", save=True)
    sp.add_argument("--before", required=True)
    cmd("guard", c_guard, "저장소가 비공개인지 확인한다(장부를 커밋하기 전에 반드시)")
    return p


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    root = Path(root) if root else Path.cwd()
    try:
        args = _parser().parse_args(argv)
        today = ledger._day(args.today) if args.today else today_kst()
        try:
            store = Store.load(root)
        except (json.JSONDecodeError, KeyError) as e:
            raise ChaseError(f"장부 파일을 읽지 못했습니다({e}). git으로 마지막 상태를 되돌려 주세요.") from None
        code = args.func(store, args, today, root)
        if args.save:
            store.save()
            _write_status(root, store, today)
        return code
    except ChaseError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    except SystemExit as e:      # -h 같은 경우
        return int(e.code or 0)
