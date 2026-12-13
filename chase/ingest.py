"""대화 기록 파일에서 list_sessions 도구 결과를 꺼내 세션 레코드로 정리한다.

Claude가 세션 목록 도구를 부르면 그 결과가 대화 기록(JSONL)에 그대로 남는다.
여기서 읽으면 Claude가 긴 목록을 손으로 옮겨 적을 필요가 없다.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .store import ChaseError
from .timeutil import parse_iso

TOOL_SUFFIX = "claude-code-remote__list_sessions"
_SAVED = re.compile(r"Output has been saved to (\S+?)\.?(?:\s|$)")
_BUCKET_PREFIX = "SESSION_STATUS_BUCKET_"
_MACHINE = "machine-id:"


def _result_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _parse_page(text: str) -> list[dict]:
    """안내문 사이에 낀 {"ccr": {"data": [...]}} 를 찾아 세션 목록을 돌려준다."""
    start = text.find('{"ccr"')
    if start < 0:
        raise ValueError("세션 목록 본문을 찾지 못함")
    end_marker = text.find("</other-session", start)
    body = text[start:end_marker if end_marker >= 0 else len(text)]
    body = body[: body.rfind("}") + 1]
    data = json.loads(body)["ccr"]["data"]
    if not isinstance(data, list):
        raise ValueError("세션 목록이 목록 모양이 아님")
    return [x for x in data if isinstance(x, dict) and x.get("id")]


def extract_session_pages(transcript: Path, since: str | None = None) -> tuple[list[dict], list[str]]:
    """(원본 세션 dict들, 읽지 못한 결과에 대한 설명).

    since(UTC ISO 시각)를 주면 그보다 먼저 받은 결과는 건너뛴다. 매일 같은 세션에서 수집하면
    대화 기록에 지난 날의 목록도 남아 있기 때문이다. 시각이 안 적힌 줄은 건너뛰지 않는다.
    """
    cutoff = parse_iso(since) if since else None
    calls: set[str] = set()
    raws: list[dict] = []
    problems: list[str] = []
    with Path(transcript).open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                row = json.loads(line)
                msg = row.get("message") or {}
            except (json.JSONDecodeError, AttributeError):
                continue
            too_old = False
            if cutoff and row.get("timestamp"):
                try:
                    too_old = parse_iso(row["timestamp"]) < cutoff
                except (ValueError, TypeError, AttributeError):
                    too_old = False
            content = msg.get("content") if isinstance(msg, dict) else None
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use" and str(block.get("name", "")).endswith(TOOL_SUFFIX):
                    calls.add(block.get("id"))
                elif block.get("type") == "tool_result" and block.get("tool_use_id") in calls and not too_old:
                    text = _result_text(block.get("content"))
                    saved = _SAVED.search(text) if '{"ccr"' not in text else None
                    try:
                        if saved:
                            text = Path(saved.group(1)).read_text(encoding="utf-8", errors="replace")
                        raws.extend(_parse_page(text))
                    except (OSError, ValueError, KeyError, TypeError) as e:
                        where = saved.group(1) if saved else f"도구 호출 {block.get('tool_use_id')}"
                        problems.append(f"세션 목록 한 페이지를 읽지 못했습니다 ({where}): {e}")
    return raws, problems


def normalize(raw: dict) -> dict:
    """세션 레코드 중 '목록에서 오는' 부분."""
    origin = raw.get("origin") or ""
    kind = raw.get("environment_kind") or ""
    all_tags = [t for t in (raw.get("tags") or []) if isinstance(t, str)]
    machine = next((t[len(_MACHINE):] for t in all_tags if t.startswith(_MACHINE)), "")
    if origin in ("android", "ios"):
        device = "휴대폰"
    elif kind == "bridge":
        device = "PC"
    elif kind == "anthropic_cloud":
        device = "클라우드"
    else:
        device = "기타"
    bucket = raw.get("status_bucket") or ""
    if bucket.startswith(_BUCKET_PREFIX):
        bucket = bucket[len(_BUCKET_PREFIX):]
    summary = raw.get("post_turn_summary") or {}
    return {
        "id": raw["id"],
        "title": (raw.get("title") or "").strip() or "(제목 없음)",
        "origin": origin,
        "environment_kind": kind,
        "device": device,
        "machine_id": machine,
        "tags": [t for t in all_tags if not t.startswith(_MACHINE)],
        "created_at": raw.get("created_at") or "",
        "updated_at": raw.get("updated_at") or raw.get("created_at") or "",
        "bucket": bucket,
        "archived": (raw.get("session_status") or "").endswith("ARCHIVED"),
        "recent_action": (summary.get("recent_action") or "").strip(),
        "needs_action": (summary.get("needs_action") or "").strip(),
    }


def find_transcript(home: Path | None = None) -> Path:
    """~/.claude/projects/*/*.jsonl 중 가장 최근에 바뀐 파일."""
    base = Path(home) if home is not None else Path.home()
    files = list((base / ".claude" / "projects").glob("*/*.jsonl"))
    if not files:
        raise ChaseError(f"대화 기록 파일을 찾지 못했습니다: {base / '.claude' / 'projects'} — --transcript 로 경로를 직접 알려 주세요.")
    return max(files, key=lambda p: p.stat().st_mtime)
