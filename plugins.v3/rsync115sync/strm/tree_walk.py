"""
清理扫描的源目录遍历（纯 I/O，无插件状态）。

Source-tree walk for the cleanup scan: pure filesystem I/O, no plugin state and
no host imports.

从 `strm_ops._scan_cleanup_pair` 抽出，便于在没有 MoviePilot 后端的机器上直接
单测，也把「哪些条目算不安全路径」的判定集中在一处。

## 语义必须与旧 `os.walk` 实现保持一致（改动时不要漂移）

- 分类用 `entry.is_dir()`（**跟随**符号链接）—— 与 `os.walk` 相同，因此符号
  链接目录会被识别为目录；
- 符号链接目录被**跳过**：不遍历、不进 files、也不标 unsafe（旧实现对 dirnames
  做 `islink` 过滤的结果）；
- 其余条目（普通文件、符号链接文件、断链、其它特殊文件）都进 files；
  `collect_unsafe=True` 时，符号链接文件/断链记入 unsafe；
- 读不了的目录静默跳过（旧 `os.walk` 默认 `onerror=None` 的行为），单个目录
  失败不得中断整轮扫描；
- 非符号链接文件必然位于 `realpath(src_root)` 之内：遍历不会经过任何符号链接
  目录，所以旧实现逐文件 `realpath` 的越界检查在这里不再需要 —— 这正是本次
  去掉每文件 realpath 的依据。删除阶段仍保留 `_is_under_root` 作最后护栏。
"""

import os
from typing import Dict, List, Set, Tuple


def walk_source_tree(src_root: str, excluded: Set[str],
                     collect_unsafe: bool = True) -> Tuple[Dict[str, List[str]], Set[str]]:
    """
    递归扫描源目录，返回 `({相对目录: [相对文件, ...]}, 不安全相对路径集合)`。

    Walk `src_root` once with `os.scandir` and return
    `(directories, unsafe_rel_paths)`.

    根目录用空串 `""` 作为目录键（与 `cleanup.plan_cleanup` 的约定一致）；
    没有文件的目录不进入结果（与旧实现 `if files:` 相同）。目录键保留原始
    名字（不替换反斜杠），文件相对路径做 `.replace("\\\\", "/")` —— 与旧实现
    逐字一致。
    """
    directories: Dict[str, List[str]] = {}
    unsafe: Set[str] = set()

    def _scan(dirpath: str, rel_dir: str) -> None:
        try:
            with os.scandir(dirpath) as it:
                entries = list(it)
        except OSError:
            # 与 os.walk(onerror=None) 一致：读不了的目录跳过，不中断扫描
            return
        files: List[str] = []
        subdirs: List[Tuple[str, str]] = []
        for entry in entries:
            name = entry.name
            try:
                is_dir = entry.is_dir()
            except OSError:
                is_dir = False
            if is_dir:
                if name in excluded:
                    continue
                try:
                    is_link = entry.is_symlink()
                except OSError:
                    is_link = False
                if is_link:
                    continue
                sub_rel = f"{rel_dir}/{name}" if rel_dir else name
                subdirs.append((os.path.join(dirpath, name), sub_rel))
                continue
            rel = f"{rel_dir}/{name}" if rel_dir else name
            rel = rel.replace("\\", "/")
            files.append(rel)
            if collect_unsafe:
                try:
                    is_link = entry.is_symlink()
                except OSError:
                    # 路径状态不明时按不安全处理（不删是安全方向）
                    is_link = True
                if is_link:
                    unsafe.add(rel)
        if files:
            directories[rel_dir] = files
        for sub_path, sub_rel in subdirs:
            _scan(sub_path, sub_rel)

    _scan(src_root, "")
    return directories, unsafe
