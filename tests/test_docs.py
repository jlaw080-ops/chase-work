"""규칙서와 절차서가 실제 명령과 어긋나지 않는지 본다."""
import re
from pathlib import Path

from chase.cli import _parser

ROOT = Path(__file__).resolve().parent.parent
DOCS = {name: (ROOT / name).read_text(encoding="utf-8") for name in ("CLAUDE.md", ".claude/skills/collect/SKILL.md")}


def _commands():
    return set(next(a for a in _parser()._actions if hasattr(a, "choices") and a.choices).choices)


def test_every_command_in_the_docs_exists():
    known = _commands()
    for name, text in DOCS.items():
        used = set(re.findall(r"python -m chase ([a-z][a-z-]+)", text))
        assert used and used <= known, (name, used - known)


def test_docs_never_show_double_quoted_values():
    """다른 세션에서 온 글을 큰따옴표에 넣으면 셸이 그 안의 `…`나 $(…)를 실행한다."""
    for name, text in DOCS.items():
        assert not re.findall(r'--[a-z-]+[ =]"', text), name
        assert "작은따옴표" in text, name


def test_skill_names_the_exact_list_tool_and_covers_resumed_oneoffs():
    skill = DOCS[".claude/skills/collect/SKILL.md"]
    assert "mcp__claude-code-remote__list_sessions" in skill and "단발 작업" in skill


def test_claude_md_covers_undo_and_sync():
    text = DOCS["CLAUDE.md"]
    for word in ("detach", "remove-record", "unrelate", "sessions --find", "git reset --hard origin/main"):
        assert word in text, word
