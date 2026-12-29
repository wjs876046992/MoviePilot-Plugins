"""rsync 执行器：命令构建、临时清单、子进程与停滞看门狗（无宿主依赖）。

从 `_execute_sync` 抽出，只依赖传入的配置值与回调，不触碰插件实例状态：
- 进度片段由 `on_segment` 回调处理（返回非进度行，进度行返回 None）；
- 进程句柄经 `on_process` 回调暴露给调用方（用于停止/进度）；
- 临时 files-from 清单在本类内创建并 `finally` 清理，异常路径也不残留。

本模块不 `import app.*`，可在无 MoviePilot 后端的机器上直接单测
（注入假 `popen` / `sleep`）。
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional


@dataclass
class RsyncResult:
    """一次 rsync 调用的结构化结果。"""

    exit_code: int
    stdout_lines: List[str]
    stderr: str
    cost_secs: int
    timed_out_hard: bool = False
    timed_out_stall: bool = False
    cmd: List[str] = field(default_factory=list)

    @property
    def timed_out(self) -> bool:
        return self.timed_out_hard or self.timed_out_stall


class RsyncRunner:
    """构建并执行一次 rsync 调用，返回 `RsyncResult`。"""

    def __init__(self, *, rsync_timeout: int, task_timeout: int,
                 on_segment: Callable[[str], Optional[str]],
                 on_process: Optional[Callable[[Any], None]] = None,
                 popen: Callable[..., Any] = subprocess.Popen,
                 sleep: Callable[[float], None] = time.sleep):
        self._rsync_timeout = int(rsync_timeout)
        self._task_timeout = int(task_timeout)
        self._on_segment = on_segment
        self._on_process = on_process
        self._popen = popen
        self._sleep = sleep
        # 看门狗刻意比 rsync 自己的 --timeout 更宽：让 rsync 先给出正经退出码，
        # 只在"活着但彻底不出声"时动手。
        self.stall_limit = self._rsync_timeout + 60

    def build_cmd(self, *, src: str, dest: str, files_from: str,
                  excludes: Optional[List[str]] = None) -> List[str]:
        """按 sync_115.sh 黄金参数构建命令（绝不加 --inplace/--partial/--temp-dir）。"""
        cmd = [
            "rsync", "-rav", "--iconv=UTF-8,UTF-8", "--protect-args",
            "--no-implied-dirs", "--size-only", "--no-perms", "--no-owner",
            "--no-group", "--omit-dir-times",
            f"--timeout={self._rsync_timeout}",
            # 整批累计进度（progress2），看板实时进度的唯一来源
            "--info=progress2",
        ]
        # 仅 rsync 守护进程(rsync://)才能用 --contimeout，本地/CD2 挂载会报错
        if "::" in dest or dest.startswith("rsync://"):
            cmd.append("--contimeout=30")
        for ex in excludes or []:
            if ex:
                cmd.append(f"--exclude={ex}")
        cmd.append(f"--files-from={files_from}")
        cmd.extend([f"{src}/", dest])
        return cmd

    def run_with_files(self, *, src: str, dest: str, rel_files: List[str],
                       excludes: Optional[List[str]] = None) -> RsyncResult:
        """写 files-from 清单、执行 rsync，并保证清单在任何路径都被清理。"""
        fd, list_file = tempfile.mkstemp(prefix="rsync115sync-", suffix=".txt")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                for item in rel_files:
                    f.write(f"{item}\n")
        except Exception:
            try:
                os.remove(list_file)
            except OSError:
                pass
            raise
        try:
            cmd = self.build_cmd(src=src, dest=dest, files_from=list_file,
                                 excludes=excludes)
            return self._run(cmd)
        finally:
            try:
                if os.path.exists(list_file):
                    os.remove(list_file)
            except OSError:
                pass

    def _run(self, cmd: List[str]) -> RsyncResult:
        start = time.time()
        # errors="replace"：文件名可能含非 UTF-8 字节，解码失败不能打断读取线程
        process = self._popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, bufsize=1, errors="replace")
        if self._on_process:
            self._on_process(process)

        stdout_lines: List[str] = []
        stderr_chunks: List[str] = []
        io_clock = {"last": time.time()}

        def _read_stdout() -> None:
            # 逐字符读：progress2 的帧用 \r 分隔，readline 会卡住整个文件
            buf = ""
            try:
                while True:
                    ch = process.stdout.read(1)
                    if not ch:
                        break
                    if ch in ("\r", "\n"):
                        if buf:
                            kept = self._on_segment(buf)
                            if kept is not None:
                                stdout_lines.append(kept)
                            buf = ""
                            io_clock["last"] = time.time()
                        continue
                    buf += ch
            except (ValueError, OSError):
                # kill 后管道关闭，读会抛 —— 与 EOF 同义
                pass
            if buf:
                kept = self._on_segment(buf)
                if kept is not None:
                    stdout_lines.append(kept)

        def _read_stderr() -> None:
            try:
                while True:
                    ch = process.stderr.read(1)
                    if not ch:
                        break
                    stderr_chunks.append(ch)
            except (ValueError, OSError):
                pass

        reader_out = threading.Thread(target=_read_stdout, daemon=True)
        reader_err = threading.Thread(target=_read_stderr, daemon=True)
        reader_out.start()
        reader_err.start()

        hard_deadline = time.time() + self._task_timeout
        timed_out_hard = timed_out_stall = False
        while True:
            if process.poll() is not None:
                break
            now = time.time()
            if now >= hard_deadline:
                timed_out_hard = True
                break
            if now - io_clock["last"] >= self.stall_limit:
                timed_out_stall = True
                break
            self._sleep(0.5)

        if timed_out_hard or timed_out_stall:
            process.kill()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

        reader_out.join(timeout=10)
        reader_err.join(timeout=10)
        exit_code = -9 if (timed_out_hard or timed_out_stall) else process.returncode
        return RsyncResult(
            exit_code=exit_code,
            stdout_lines=stdout_lines,
            stderr="".join(stderr_chunks),
            cost_secs=int(time.time() - start),
            timed_out_hard=timed_out_hard,
            timed_out_stall=timed_out_stall,
            cmd=cmd,
        )
