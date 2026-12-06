import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parents[1]


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)


def _prepare(root):
    shutil.copytree(REPO / "tools", root / "tools",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")


def _commit(root, message):
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", message)


def _event(root, paths):
    event = root / "automation_intelligence/mcp_interface/events/e.json"
    event.parent.mkdir(parents=True, exist_ok=True)
    event.write_text(json.dumps({
        "event_id": "gate-test",
        "at_utc": "2026-12-06T00:00:00Z",
        "category": "AUDIT",
        "status": "completed",
        "severity": "low",
        "summary": "gate test",
        "surface": "test",
        "source": "FLOW_AUTOMATION",
        "paths": paths,
        "evidence": [],
        "execution_authorized": False,
    }))


def _run(root):
    env = dict(os.environ)
    env.pop("GITHUB_BASE_REF", None)
    script = root / "tools/check_mcp_event_contract.py"
    return subprocess.run([sys.executable, str(script)], cwd=root, env=env,
                          capture_output=True, text=True)


def _single_commit(root, path):
    _prepare(root)
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x\n")
    _commit(root, "only commit")


def _two_commits(root, path, event_paths=None):
    _prepare(root)
    (root / "README.md").write_text("base\n")
    _commit(root, "base")
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x\n")
    if event_paths is not None:
        _event(root, event_paths)
    _commit(root, "change")


def test_no_comparison_base_fails_closed(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _single_commit(root, "icarus_engine/x.py")
    result = _run(root)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "no comparison base" in result.stdout


@pytest.mark.parametrize("path", [
    "icarus_engine/x.py",
    "tools/x_tool.py",
    "cl_lab/x.py",
    ".github/workflows/tests.yml",
])
def test_newly_critical_prefixes_require_an_event(tmp_path, path):
    root = tmp_path / "repo"
    root.mkdir()
    _two_commits(root, path)
    result = _run(root)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "without an MCP interface event" in result.stdout
    assert path in result.stdout


def test_event_covering_a_tools_change_passes(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _two_commits(root, "tools/x_tool.py", event_paths=["tools/x_tool.py"])
    result = _run(root)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "MCP contract OK" in result.stdout
