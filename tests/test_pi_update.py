"""Оновлення Pi з Mac: лише запушений коміт, Pi сама бере код із GitHub (server.pi_updates update по SSH)."""
import json
import subprocess

import pytest

from server import pi_update as u

HEAD, REMOTE = "a" * 40, "b" * 40


class Run:
    """Синтетичні git і ssh: що відповідає GitHub і що друкує Pi задає тест."""

    def __init__(self, remote=REMOTE, ancestor=True, dirty="", pi=None, ssh_code=0):
        self.remote, self.ancestor, self.dirty, self.ssh_code = remote, ancestor, dirty, ssh_code
        self.pi = {"phase": "done", "changed": True, "units": [], "restart_failed": []} if pi is None else pi
        self.calls = []

    def __call__(self, args, **kw):
        self.calls.append(args)
        if args[0] == "ssh":
            out = json.dumps(self.pi, ensure_ascii=False) if isinstance(self.pi, dict) else self.pi
            return subprocess.CompletedProcess(args, self.ssh_code, "Оновлюю…\n" + out + "\n", "")
        cmd = args[3]
        if cmd == "rev-parse":
            return subprocess.CompletedProcess(args, 0, HEAD + "\n", "")
        if cmd == "status":
            return subprocess.CompletedProcess(args, 0, self.dirty, "")
        if cmd == "ls-remote":
            return subprocess.CompletedProcess(args, 0 if self.remote else 2, f"{self.remote}\trefs/heads/main\n" if self.remote else "", "")
        if cmd == "merge-base":
            return subprocess.CompletedProcess(args, 0 if self.ancestor else 1, "", "")
        raise AssertionError(args)


def run_update(tmp_path, run):
    update = u.PiUpdate(tmp_path, "pi@test", run=run)
    update.start()
    update.thread.join(5)
    return update


def test_pushed_commit_asks_pi_to_update_itself(tmp_path):
    run = Run(pi={"phase": "done", "changed": True, "units": ["node"], "restart_failed": []})
    update = run_update(tmp_path, run)
    assert update.state["phase"] == "done" and update.state["units"] == ["node"] and update.state["changed"]
    ssh = next(c for c in run.calls if c[0] == "ssh")
    assert ssh[-1] == u.COMMAND and "BatchMode=yes" in ssh
    assert not any("archive" in c or "cat" in " ".join(c) for c in run.calls), "файли з Mac більше не їдуть"


@pytest.mark.parametrize("run, text", [
    (Run(ancestor=False), "git push"),
    (Run(dirty=" M server/a.py\n"), "commit і push"),
    (Run(remote=""), "GitHub недоступний"),
])
def test_refuses_what_pi_cannot_take_from_github(tmp_path, run, text):
    with pytest.raises(u.UpdateError, match=text):
        u.PiUpdate(tmp_path, "pi@test", run=run).start()
    assert not any(c[0] == "ssh" for c in run.calls)


def test_same_commit_as_github_is_fine(tmp_path):
    assert run_update(tmp_path, Run(remote=HEAD, ancestor=False)).state["phase"] == "done"


@pytest.mark.parametrize("run, text", [
    (Run(pi={"phase": "failed", "error": "Новий код не завантажується; повернуто попередній"}, ssh_code=1), "повернуто попередній"),
    (Run(pi="", ssh_code=255), "SSH до Pi недоступний"),
    (Run(pi="No module named server.pi_updates", ssh_code=1), "git-setup.sh"),
])
def test_pi_failures_are_explained(tmp_path, run, text):
    update = run_update(tmp_path, run)
    assert update.state["phase"] == "failed" and text in update.state["error"]


def test_without_host_is_refused(tmp_path):
    with pytest.raises(u.UpdateError):
        u.PiUpdate(tmp_path, None).start()


def test_update_and_move_exclude_each_other(tmp_path):
    from shared.busy import exclusive
    run = Run()
    update = u.PiUpdate(tmp_path, "pi@test", run=run)
    with exclusive(tmp_path):
        update.update()
    assert update.state["phase"] == "failed" and "Вже триває" in update.state["error"]
    assert not any(c[0] == "ssh" for c in run.calls)
    update.update()
    assert update.state["phase"] == "done"
