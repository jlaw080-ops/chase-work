"""저장소가 비공개인지 확인한다. 확인하지 못하면 '비공개 아님'으로 본다(안전한 쪽)."""
from __future__ import annotations

import re
import subprocess


def repo_slug(remote_url: str) -> str | None:
    """원격 주소에서 '소유자/저장소'를 꺼낸다."""
    m = re.search(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$", (remote_url or "").strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def is_private(remote_url: str, run=subprocess.run) -> bool:
    slug = repo_slug(remote_url)
    if not slug:
        return False
    try:
        r = run(["gh", "api", f"repos/{slug}", "--jq", ".private"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and (r.stdout or "").strip() == "true"
