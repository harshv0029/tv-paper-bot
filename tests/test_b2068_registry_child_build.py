"""B-2068: on the server the strategy registry is built by a short-lived child process (about 300 MB less memory held)."""
import hashlib
import os
import subprocess
import sys

import pytest

import strategy_registry as sr

CODE = ("import hashlib, strategy_registry as s; "
        "print(s.BUILT_IN_CHILD, len(s.REGISTRY), hashlib.sha256('\\n'.join(map(repr, s.REGISTRY)).encode()).hexdigest())")


def test_the_child_hands_over_the_same_rows_in_the_same_order():
    env = dict(os.environ, REGISTRY_CHILD_BUILD="1")
    out = subprocess.run([sys.executable, "-c", CODE], env=env, capture_output=True, text=True, timeout=300).stdout.split()
    assert out == ["True", str(len(sr.REGISTRY)), hashlib.sha256("\n".join(map(repr, sr.REGISTRY)).encode()).hexdigest()]


def test_only_on_render_unless_asked(monkeypatch):
    for k in ("RENDER", "REGISTRY_CHILD_BUILD", "REGISTRY_IN_CHILD"):
        monkeypatch.delenv(k, raising=False)
    assert sr._child_build_wanted() is False
    monkeypatch.setenv("RENDER", "true")
    assert sr._child_build_wanted() is True
    monkeypatch.setenv("REGISTRY_IN_CHILD", "1")
    assert sr._child_build_wanted() is False  # the child never starts a child
    monkeypatch.delenv("REGISTRY_IN_CHILD")
    monkeypatch.setenv("REGISTRY_CHILD_BUILD", "0")
    assert sr._child_build_wanted() is False


@pytest.mark.parametrize("fail", ["raises", "no file", "too few rows"])
def test_any_failure_leaves_the_registry_to_the_old_way(monkeypatch, fail):
    monkeypatch.setenv("REGISTRY_CHILD_BUILD", "1")
    n, seen = len(sr.REGISTRY), {}

    def run(cmd, env, **k):
        seen.update(env=env)
        if fail == "raises":
            raise subprocess.TimeoutExpired(cmd, 1)
        if fail == "too few rows":
            import pickle
            with open(cmd[-1], "wb") as f:
                pickle.dump(sr.REGISTRY[:5], f)
    monkeypatch.setenv("KOTAK_NEO_API_TOKEN", "secret")
    monkeypatch.setattr(sr.subprocess, "run", run)
    assert sr._rows_from_child() is False and len(sr.REGISTRY) == n
    assert "secret" not in seen["env"].values()
