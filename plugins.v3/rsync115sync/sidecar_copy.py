"""
刮削伴生文件复制到 strm 目录的纯逻辑与本地文件操作。

Pure helpers and local file operations for copying scraped sidecar files from a
mapping's source root into its strm directory.

无宿主依赖（不导入 `app.*`、不导入插件包内其他模块），可被单测按文件路径
直接加载。默认扩展名由调用方传入（唯一来源是 `constants.DEFAULT_SIDECAR_COPY_EXTENSIONS`），
本模块不内置第二份默认值。

只写目标文件，不删除目标端任何文件；写入采用「目标目录内唯一临时文件 +
os.replace」，避免媒体服务器读到写了一半的图片/nfo。
"""

import os
import shutil
import stat
import tempfile
from typing import Dict, Iterable, List, Set, Tuple


# 强制剔除的危险扩展名：.strm 是 strm 插件生成的指针文件，覆盖会破坏播放。
_FORBIDDEN_EXTS = {"strm"}


def parse_cursor_entry(entry: object) -> Tuple[float, str]:
    """
    把持久化的单个侧车游标项解析为 (cursor, strm_dir)。

    Parse one persisted cursor entry into `(cursor_ts, strm_dir)`. Non-dict or
    corrupt values yield `(0.0, "")` so callers fall back to the initial baseline.
    """
    if not isinstance(entry, dict):
        return 0.0, ""
    try:
        cursor_ts = float(entry.get("cursor") or 0.0)
    except (TypeError, ValueError):
        cursor_ts = 0.0
    return cursor_ts, str(entry.get("strm_dir") or "")


def parse_extensions(raw: str, default: str) -> Tuple[Set[str], List[str]]:
    """
    解析扩展名配置，返回 (允许的扩展名集合, 被剔除的危险扩展名列表)。

    Parse a comma-separated extension list. Empty/whitespace input falls back to
    `default` (matching the existing media_extensions convention). Tokens are
    stripped of whitespace and leading dots and lower-cased; dangerous entries
    (`.strm`) are dropped and reported so the caller can log a warning.
    """
    text = str(raw or "").strip()
    if not text:
        text = str(default or "")
    allowed: Set[str] = set()
    rejected: Set[str] = set()
    for token in text.split(","):
        ext = token.strip().lstrip(".").lower()
        if not ext:
            continue
        if ext in _FORBIDDEN_EXTS:
            rejected.add(ext)
            continue
        allowed.add(ext)
    return allowed, sorted(rejected)


def is_sidecar_name(name: str, exts: Set[str]) -> bool:
    """文件名扩展名（大小写不敏感）是否在允许集合中。"""
    ext = os.path.splitext(str(name or ""))[1].lstrip(".").lower()
    return bool(ext) and ext in exts


def is_safe_rel_path(rel_path: str) -> bool:
    """
    相对路径是否安全：非空、非绝对路径、无 `..` 分量、无盘符。

    Guard against path traversal when joining a scanned relative path onto the
    destination root.
    """
    text = str(rel_path or "")
    if not text or "\x00" in text:
        return False
    if os.path.isabs(text) or text.startswith(("/", "\\")):
        return False
    if os.path.splitdrive(text)[0]:
        return False
    parts = text.replace("\\", "/").split("/")
    return all(part not in ("", "..") for part in parts)


def should_skip_copy(src_size: int, src_mtime: float,
                     dst_size: int, dst_mtime: float,
                     tolerance: float = 1.0) -> bool:
    """
    目标已是最新时跳过：大小相同且目标 mtime 不早于源 mtime − 容差。

    Skip when the destination already matches: same size and destination mtime
    not older than the source mtime minus a small timestamp-precision tolerance.
    """
    if int(src_size) != int(dst_size):
        return False
    return float(dst_mtime) >= float(src_mtime) - float(tolerance)


def copy_sidecar_file(src_root: str, strm_dir: str, rel_path: str,
                      *, mtime_tolerance: float = 1.0) -> str:
    """
    复制单个侧车文件，返回状态：`copied` / `skipped` / `gone`。

    Copy one sidecar file atomically. Returns:
      · `copied`  — written (temp file in the destination dir + os.replace);
      · `skipped` — source is not a regular file, or destination is already up to date;
      · `gone`    — source vanished before it could be read (not a failure).

    Raises `ValueError` for an unsafe relative path and `OSError` for real I/O
    failures (the temp file is removed before the exception propagates).
    """
    if not is_safe_rel_path(rel_path):
        raise ValueError(f"unsafe relative path: {rel_path!r}")
    src_path = os.path.join(src_root, rel_path)
    dst_path = os.path.join(strm_dir, rel_path)
    try:
        src_lstat = os.lstat(src_path)
        if stat.S_ISLNK(src_lstat.st_mode) or not stat.S_ISREG(src_lstat.st_mode):
            return "skipped"
    except FileNotFoundError:
        return "gone"

    try:
        dst_stat = os.stat(dst_path)
    except OSError:
        dst_stat = None
    if (dst_stat is not None and stat.S_ISREG(dst_stat.st_mode)
            and should_skip_copy(src_lstat.st_size, src_lstat.st_mtime,
                                 dst_stat.st_size, dst_stat.st_mtime,
                                 tolerance=mtime_tolerance)):
        return "skipped"

    dst_dir = os.path.dirname(dst_path) or strm_dir
    fd = None
    tmp_path = None
    try:
        try:
            src_fh = open(src_path, "rb")
        except FileNotFoundError:
            return "gone"
        os.makedirs(dst_dir, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=dst_dir, prefix=".sidecar-", suffix=".tmp")
        with src_fh as in_fh, os.fdopen(fd, "wb") as out_fh:
            fd = None
            shutil.copyfileobj(in_fh, out_fh, length=1024 * 1024)
        os.chmod(tmp_path, stat.S_IMODE(src_lstat.st_mode))
        os.utime(tmp_path, ns=(src_lstat.st_atime_ns, src_lstat.st_mtime_ns))
        os.replace(tmp_path, dst_path)
        tmp_path = None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    return "copied"


def copy_sidecar_files(src_root: str, strm_dir: str,
                       rel_paths: Iterable[str],
                       *, mtime_tolerance: float = 1.0) -> Dict[str, object]:
    """
    批量复制侧车文件，返回汇总结果。

    Copy a batch of sidecar files and return
    `{copied, skipped, gone, failed, failed_paths, errors}`.
    `FileNotFoundError` on the source is counted as `gone` (not a failure) so the
    caller's cursor can still advance; other `OSError`s are recorded in
    `failed`/`failed_paths`/`errors` so the caller keeps the cursor and retries.
    """
    copied = 0
    skipped = 0
    gone = 0
    failed_paths: List[str] = []
    errors: Dict[str, str] = {}
    for rel_path in rel_paths:
        try:
            status = copy_sidecar_file(
                src_root, strm_dir, rel_path, mtime_tolerance=mtime_tolerance)
        except ValueError:
            skipped += 1
            continue
        except OSError as exc:
            failed_paths.append(rel_path)
            errors[rel_path] = str(exc)
            continue
        if status == "copied":
            copied += 1
        elif status == "gone":
            gone += 1
        else:
            skipped += 1
    return {
        "copied": copied,
        "skipped": skipped,
        "gone": gone,
        "failed": len(failed_paths),
        "failed_paths": failed_paths,
        "errors": errors,
    }
