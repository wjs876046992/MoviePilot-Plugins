"""RsyncRunner 无后端单测：命令构建、进度分类、临时清单清理、停滞看门狗。"""
import importlib.util
import io
import os
import sys
from pathlib import Path

RUNNER_PATH = Path(__file__).resolve().parents[3] / "plugins.v3" / "rsync115sync" / "sync" / "runner.py"


def _load():
    spec = importlib.util.spec_from_file_location("_rsync_runner_test", RUNNER_PATH)
    mod = importlib.util.module_from_spec(spec)
    # dataclass + string annotations 需要在 sys.modules 里能查到模块
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class _FakeProc:
    def __init__(self, out="", err="", code=0, alive=False):
        self.stdout = io.StringIO(out)
        self.stderr = io.StringIO(err)
        self.returncode = code
        self._alive = alive
        self.killed = False

    def poll(self):
        return None if self._alive else self.returncode

    def kill(self):
        self.killed = True
        self._alive = False
        self.returncode = -9

    def wait(self, timeout=None):
        self._alive = False
        return self.returncode


def test_build_cmd_golden_args_and_contimeout():
    m = _load()
    r = m.RsyncRunner(rsync_timeout=120, task_timeout=600, on_segment=lambda s: s)
    cmd = r.build_cmd(src="/a", dest="/b", files_from="/tmp/list.txt",
                      excludes=["@eaDir", "*.tmp"])
    assert cmd[0] == "rsync" and "-rav" in cmd
    assert "--size-only" in cmd and "--info=progress2" in cmd
    assert "--contimeout=30" not in cmd
    assert "--exclude=@eaDir" in cmd and "--exclude=*.tmp" in cmd
    assert "--files-from=/tmp/list.txt" in cmd
    assert cmd[-2:] == ["/a/", "/b"]
    cmd2 = r.build_cmd(src="/a", dest="rsync://host/mod", files_from="/x", excludes=[])
    assert "--contimeout=30" in cmd2


def test_run_with_files_filters_progress_and_cleans_list(tmp_path):
    m = _load()
    captured = {}

    def fake_popen(cmd, **kw):
        captured["cmd"] = cmd
        return _FakeProc(out="fileA.mkv\r  1,234 50%  2.0MB/s\rfileB.srt\n", code=0)

    def on_segment(s):
        return None if "%" in s else s  # 含 % 的视为进度帧，过滤

    r = m.RsyncRunner(rsync_timeout=120, task_timeout=600,
                      on_segment=on_segment, popen=fake_popen)
    res = r.run_with_files(src=str(tmp_path), dest=str(tmp_path),
                           rel_files=["a.mkv", "b.srt"], excludes=[])
    assert res.exit_code == 0
    assert res.stdout_lines == ["fileA.mkv", "fileB.srt"]
    list_path = [c for c in captured["cmd"] if c.startswith("--files-from=")][0].split("=", 1)[1]
    assert not os.path.exists(list_path), "临时 files-from 清单必须被清理"
    assert res.cost_secs >= 0


def test_run_with_files_cleans_list_on_popen_error(tmp_path):
    m = _load()
    captured = {}

    def fake_popen(cmd, **kw):
        captured["cmd"] = cmd
        raise FileNotFoundError("rsync not found")

    r = m.RsyncRunner(rsync_timeout=120, task_timeout=600,
                      on_segment=lambda s: s, popen=fake_popen)
    try:
        r.run_with_files(src=str(tmp_path), dest=str(tmp_path), rel_files=["a"], excludes=[])
    except FileNotFoundError:
        pass
    list_path = [c for c in captured["cmd"] if c.startswith("--files-from=")][0].split("=", 1)[1]
    assert not os.path.exists(list_path), "Popen 失败时清单也必须被清理"


def test_stall_watchdog_kills_and_marks_timeout(tmp_path):
    m = _load()
    proc = _FakeProc(out="", err="", code=0, alive=True)

    def fake_popen(cmd, **kw):
        return proc

    r = m.RsyncRunner(rsync_timeout=120, task_timeout=600,
                      on_segment=lambda s: s, popen=fake_popen)
    r.stall_limit = 1  # 注入短看门狗，避免测试等待
    res = r.run_with_files(src=str(tmp_path), dest=str(tmp_path), rel_files=["a"], excludes=[])
    assert res.timed_out_stall and res.exit_code == -9
    assert proc.killed
