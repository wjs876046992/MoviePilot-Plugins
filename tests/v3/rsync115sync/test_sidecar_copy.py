"""
刮削伴生文件复制纯逻辑测试（sidecar_copy.py + paths.paths_overlap）。

Backend-free tests for the sidecar copy helpers and the shared path-overlap helper.

**不依赖 MoviePilot 后端**：两个模块都只用标准库，按文件路径加载，
可用 `pytest --noconftest` 直接跑。
"""

import importlib.util
import os
import sys
import types
from pathlib import Path

import pytest


def _plugin_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync"
        if (p / "sync" / "sidecar_copy.py").is_file():
            return p
    raise RuntimeError("rsync115sync plugin dir not found")


_PLUGIN_DIR = _plugin_dir()


def _load_sidecar_copy():
    spec = importlib.util.spec_from_file_location(
        "_rsync115sync_sidecar_copy_test", _PLUGIN_DIR / "sync" / "sidecar_copy.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_paths():
    pkg_name = "_rsync115sync_paths_test_pkg"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(_PLUGIN_DIR)]
    sys.modules[pkg_name] = pkg
    for name in ("constants", "paths"):
        full = f"{pkg_name}.{name}"
        spec = importlib.util.spec_from_file_location(full, _PLUGIN_DIR / "core" / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
    return sys.modules[f"{pkg_name}.paths"]


sidecar_copy = _load_sidecar_copy()
paths = _load_paths()
DEFAULT_EXTS = "jpg,png,nfo,srt,ass,ssa"


def _write(root, rel, data=b"hello"):
    full = os.path.join(root, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as fh:
        fh.write(data)
    return full


def test_parse_extensions_normalizes_and_filters_strm():
    exts, rejected = sidecar_copy.parse_extensions("JPG, .png ,nfo,strm", DEFAULT_EXTS)
    assert exts == {"jpg", "png", "nfo"}
    assert rejected == ["strm"]


def test_parse_extensions_empty_falls_back_to_default():
    exts, rejected = sidecar_copy.parse_extensions("  ", DEFAULT_EXTS)
    assert exts == {"jpg", "png", "nfo", "srt", "ass", "ssa"}
    assert rejected == []


def test_copy_new_file_creates_dirs_preserves_mtime_and_leaves_no_temp(tmp_path):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    src_file = _write(src, "森泽佳奈/MIAB-201/poster.jpg", b"poster-bytes")
    os.utime(src_file, (1700000000, 1700000000))

    result = sidecar_copy.copy_sidecar_files(src, strm, ["森泽佳奈/MIAB-201/poster.jpg"])
    dst_file = os.path.join(strm, "森泽佳奈/MIAB-201/poster.jpg")
    assert result["copied"] == 1
    assert result["failed"] == 0
    assert open(dst_file, "rb").read() == b"poster-bytes"
    assert int(os.stat(dst_file).st_mtime) == 1700000000
    assert sorted(os.listdir(os.path.dirname(dst_file))) == ["poster.jpg"]


def test_same_size_and_not_older_destination_is_skipped(tmp_path):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    src_file = _write(src, "TV/E01.nfo", b"aaaa")
    dst_file = _write(strm, "TV/E01.nfo", b"bbbb")
    os.utime(src_file, (1700000000, 1700000000))
    os.utime(dst_file, (1700000005, 1700000005))

    result = sidecar_copy.copy_sidecar_files(src, strm, ["TV/E01.nfo"])
    assert result["copied"] == 0
    assert result["skipped"] == 1
    assert open(dst_file, "rb").read() == b"bbbb"


def test_same_size_within_one_second_tolerance_is_skipped(tmp_path):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    src_file = _write(src, "TV/E01.nfo", b"aaaa")
    dst_file = _write(strm, "TV/E01.nfo", b"bbbb")
    os.utime(src_file, (1700000000.5, 1700000000.5))
    os.utime(dst_file, (1700000000.0, 1700000000.0))

    result = sidecar_copy.copy_sidecar_files(src, strm, ["TV/E01.nfo"])
    assert result["skipped"] == 1
    assert open(dst_file, "rb").read() == b"bbbb"


def test_same_size_with_newer_source_over_one_second_is_copied(tmp_path):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    src_file = _write(src, "TV/E01.nfo", b"new!")
    dst_file = _write(strm, "TV/E01.nfo", b"old!")
    os.utime(dst_file, (1700000000, 1700000000))
    os.utime(src_file, (1700000005, 1700000005))

    result = sidecar_copy.copy_sidecar_files(src, strm, ["TV/E01.nfo"])
    assert result["copied"] == 1
    assert open(dst_file, "rb").read() == b"new!"


def test_different_size_overwrites_destination(tmp_path):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    _write(src, "TV/E01.srt", b"longer subtitle")
    dst_file = _write(strm, "TV/E01.srt", b"old")
    os.utime(dst_file, (1700000005, 1700000005))

    result = sidecar_copy.copy_sidecar_files(src, strm, ["TV/E01.srt"])
    assert result["copied"] == 1
    assert open(dst_file, "rb").read() == b"longer subtitle"


def test_missing_source_is_counted_gone_not_failed(tmp_path):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    os.makedirs(src, exist_ok=True)
    os.makedirs(strm, exist_ok=True)

    result = sidecar_copy.copy_sidecar_files(src, strm, ["TV/gone.jpg"])
    assert result["gone"] == 1
    assert result["failed"] == 0
    assert result["failed_paths"] == []


def test_copy_failure_keeps_existing_destination_and_cleans_temp(tmp_path, monkeypatch):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    _write(src, "TV/E01.nfo", b"new-content")
    dst_file = _write(strm, "TV/E01.nfo", b"old")

    def boom(_src, _dst):
        raise OSError("disk full")

    monkeypatch.setattr(sidecar_copy.os, "replace", boom)
    result = sidecar_copy.copy_sidecar_files(src, strm, ["TV/E01.nfo"])
    assert result["failed"] == 1
    assert result["failed_paths"] == ["TV/E01.nfo"]
    assert open(dst_file, "rb").read() == b"old"
    assert sorted(os.listdir(os.path.dirname(dst_file))) == ["E01.nfo"]


@pytest.mark.parametrize("rel", ["../escape.jpg", "/abs/poster.jpg", "TV/../../x.jpg"])
def test_unsafe_relative_path_is_rejected(tmp_path, rel):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    with pytest.raises(ValueError):
        sidecar_copy.copy_sidecar_file(src, strm, rel)
    result = sidecar_copy.copy_sidecar_files(src, strm, [rel])
    assert result["copied"] == 0
    assert result["failed"] == 0


def test_symlink_source_is_skipped(tmp_path):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    external = _write(str(tmp_path / "outside"), "secret.jpg", b"secret")
    os.makedirs(os.path.join(src, "TV"), exist_ok=True)
    os.symlink(external, os.path.join(src, "TV", "link.jpg"))

    result = sidecar_copy.copy_sidecar_files(src, strm, ["TV/link.jpg"])
    assert result["copied"] == 0
    assert result["skipped"] == 1
    assert not os.path.exists(os.path.join(strm, "TV", "link.jpg"))


def test_paths_overlap_same_child_and_sibling(tmp_path):
    a = str(tmp_path / "9KG")
    os.makedirs(os.path.join(a, "sub"), exist_ok=True)
    assert paths.paths_overlap(a, a) is True
    assert paths.paths_overlap(a, os.path.join(a, "sub")) is True
    assert paths.paths_overlap(os.path.join(a, "sub"), a) is True
    assert paths.paths_overlap(a, str(tmp_path / "9KG-old")) is False


def test_copied_file_inherits_source_permission_bits(tmp_path):
    import stat as stat_mod
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    src_file = _write(src, "TV/poster.jpg", b"poster")
    os.chmod(src_file, 0o644)

    result = sidecar_copy.copy_sidecar_files(src, strm, ["TV/poster.jpg"])
    dst = os.path.join(strm, "TV/poster.jpg")
    assert result["copied"] == 1
    assert stat_mod.S_IMODE(os.stat(dst).st_mode) == 0o644


def test_destination_missing_error_is_failure_not_gone(tmp_path, monkeypatch):
    src = str(tmp_path / "src")
    strm = str(tmp_path / "strm")
    _write(src, "TV/poster.jpg", b"poster")

    def missing_dst(_src, _dst):
        raise FileNotFoundError("destination mount missing")

    monkeypatch.setattr(sidecar_copy.os, "replace", missing_dst)
    result = sidecar_copy.copy_sidecar_files(src, strm, ["TV/poster.jpg"])
    assert result["gone"] == 0
    assert result["failed"] == 1
    assert result["failed_paths"] == ["TV/poster.jpg"]


def test_parse_cursor_entry_handles_dict_and_corrupt_values():
    assert sidecar_copy.parse_cursor_entry({"cursor": 123.5, "strm_dir": "/a"}) == (123.5, "/a")
    assert sidecar_copy.parse_cursor_entry({"cursor": "bad", "strm_dir": "/a"}) == (0.0, "/a")
    assert sidecar_copy.parse_cursor_entry("bad") == (0.0, "")
