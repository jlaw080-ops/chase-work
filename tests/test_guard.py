import types

from chase.guard import is_private, repo_slug


def test_is_private_parses_gh_output():
    calls = []

    def fake(cmd, **k):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="true\n")
    assert is_private("https://github.com/o/r.git", run=fake) is True
    assert calls[0][:3] == ["gh", "api", "repos/o/r"]


def test_is_private_false_on_public_or_error():
    ok = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="false\n")
    bad = lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="")

    def missing(*a, **k):
        raise FileNotFoundError("gh")
    assert is_private("https://github.com/o/r", run=ok) is False
    assert is_private("https://github.com/o/r", run=bad) is False
    assert is_private("https://github.com/o/r", run=missing) is False
    assert is_private("", run=ok) is False


def test_repo_slug_shapes():
    assert repo_slug("https://github.com/o/r.git") == "o/r"
    assert repo_slug("git@github.com:o/r.git") == "o/r"
    assert repo_slug("http://local_proxy@127.0.0.1:1234/git/o/r") == "o/r"
    assert repo_slug("nonsense") is None
