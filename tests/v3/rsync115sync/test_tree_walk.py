"""
清理扫描源目录遍历（tree_walk.walk_source_tree）的语义测试。

Semantics of the cleanup scan's source-tree walk.

从 `strm_ops._scan_cleanup_pair` 抽出后，本文件钉住它必须与旧 `os.walk`
实现逐项一致的边界：排除目录、符号链接文件/目录、断链、读不了的目录、
以及 `collect_unsafe=False`（重叠映射的待清理展示）的行为。

**不依赖 MoviePilot 后端**：tree_walk.py 只用标准库，按路径直接加载，
可用 `pytest --noconftest` 直接跑。
"""

import importlib.util
import os
from pathlib import Path

import pytest


def _load_tree_walk():
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync" / "strm" / "tree_walk.py"
        if p.is_file():
            spec = importlib.util.spec_from_file_location("_rsync115sync_tree_walk_test", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise RuntimeError("tree_walk.py not found")


tree_walk = _load_tree_walk()


def _write(root, rel, data=b"x"):
    full = os.path.join(root, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as fh:
        fh.write(data)
    return full


def test_nested_tree_and_root_files(tmp_path):
    root = str(tmp_path)
    _write(root, "root.mkv")
    _write(root, "TV/E01.mkv")
    _write(root, "TV/E01.srt")
    _write(root, "TV/Season 01/E02.mkv")
    os.makedirs(os.path.join(root, "empty"), exist_ok=True)

    dirs, unsafe = tree_walk.walk_source_tree(root, set())
    assert set(dirs) == {"", "TV", "TV/Season 01"}
    assert sorted(dirs[""]) == ["root.mkv"]
    assert sorted(dirs["TV"]) == ["TV/E01.mkv", "TV/E01.srt"]
    assert dirs["TV/Season 01"] == ["TV/Season 01/E02.mkv"]
    assert unsafe == set()


def test_excluded_directory_is_skipped(tmp_path):
    root = str(tmp_path)
    _write(root, "TV/E01.mkv")
    _write(root, "@eaDir/thumb.mkv")
    _write(root, "TV/#recycle/old.mkv")

    dirs, _ = tree_walk.walk_source_tree(root, {"@eaDir", "#recycle"})
    assert set(dirs) == {"TV"}
    assert dirs["TV"] == ["TV/E01.mkv"]


def test_symlink_file_is_listed_and_marked_unsafe(tmp_path):
    root = str(tmp_path)
    _write(root, "TV/E01.mkv")
    external = _write(root, "external.txt")
    link = os.path.join(root, "TV", "link.srt")
    os.symlink(external, link)

    dirs, unsafe = tree_walk.walk_source_tree(root, set())
    assert sorted(dirs["TV"]) == ["TV/E01.mkv", "TV/link.srt"]
    assert unsafe == {"TV/link.srt"}


def test_broken_symlink_is_listed_and_marked_unsafe(tmp_path):
    root = str(tmp_path)
    _write(root, "TV/E01.mkv")
    os.symlink(os.path.join(root, "missing-target"), os.path.join(root, "TV", "broken.srt"))

    dirs, unsafe = tree_walk.walk_source_tree(root, set())
    assert "TV/broken.srt" in dirs["TV"]
    assert unsafe == {"TV/broken.srt"}


def test_symlink_directory_is_skipped_not_unsafe(tmp_path):
    """符号链接目录：不遍历、不进 files、也不标 unsafe（与旧实现一致）。"""
    root = str(tmp_path / "src")
    _write(root, "TV/E01.mkv")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.mkv").write_bytes(b"x")
    os.symlink(str(outside), os.path.join(root, "TV", "linked_dir"))

    dirs, unsafe = tree_walk.walk_source_tree(root, set())
    assert dirs == {"TV": ["TV/E01.mkv"]}
    assert unsafe == set()


def test_collect_unsafe_false_keeps_symlink_files_but_does_not_mark(tmp_path):
    root = str(tmp_path)
    _write(root, "TV/E01.mkv")
    external = _write(root, "external.txt")
    os.symlink(external, os.path.join(root, "TV", "link.srt"))

    dirs, unsafe = tree_walk.walk_source_tree(root, set(), collect_unsafe=False)
    assert "TV/link.srt" in dirs["TV"]
    assert unsafe == set()


def test_unreadable_directory_is_skipped_without_aborting(tmp_path, monkeypatch):
    """读不了的目录静默跳过（旧 os.walk 默认行为），其余目录照常扫描。"""
    root = str(tmp_path)
    _write(root, "TV/E01.mkv")
    _write(root, "Denied/E02.mkv")
    real_scandir = os.scandir

    def fake_scandir(path):
        if os.path.basename(str(path)) == "Denied":
            raise PermissionError("denied")
        return real_scandir(path)

    monkeypatch.setattr(tree_walk.os, "scandir", fake_scandir)
    dirs, unsafe = tree_walk.walk_source_tree(root, set())
    assert set(dirs) == {"TV"}
    assert dirs["TV"] == ["TV/E01.mkv"]
    assert unsafe == set()
