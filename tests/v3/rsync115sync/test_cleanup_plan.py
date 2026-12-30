import importlib.util
from pathlib import Path


def _load_cleanup():
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync" / "strm" / "cleanup.py"
        if p.is_file():
            spec = importlib.util.spec_from_file_location("_rsync115sync_cleanup_test", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise RuntimeError("cleanup.py not found")


cleanup = _load_cleanup()


def _plan(dirs, *, strm=None, blocked=(), ignored=(), stable=None,
          unsafe=(), now=10000.0, quiet=3600.0, video_exts=("mkv", "mp4")):
    strm_set = set(strm or ())
    blocked_set = set(blocked or ())
    ignored_set = set(ignored or ())
    stable_map = dict(stable or {})
    return cleanup.plan_cleanup(
        dirs,
        video_exts=video_exts,
        strm_exists=lambda rel: rel in strm_set,
        key_blocked=lambda rel: rel in blocked_set,
        is_ignored=lambda rel: rel in ignored_set,
        stable_ts=lambda rel: stable_map.get(rel, now - quiet - 1),
        now_ts=now,
        quiet_secs=quiet,
        unsafe_paths=set(unsafe or ()),
    )


def test_single_confirmed_video_and_sidecar_deleted():
    """Covers AE1: 单视频 + 字幕且 strm 存在 → 整个目录可清理。"""
    dirs = {"剧集/Season 01": ["剧集/Season 01/E01.mkv", "剧集/Season 01/E01.srt"]}
    res = _plan(dirs, strm={"剧集/Season 01/E01.mkv"})
    assert res["plans"] == [{
        "dir": "剧集/Season 01",
        "files": ["剧集/Season 01/E01.mkv", "剧集/Season 01/E01.srt"],
    }]
    assert res["skipped"] == {}


def test_directory_with_missing_strm_is_skipped_whole():
    """Covers AE2: 同目录两视频缺一个 strm → 整个目录不可清理。"""
    dirs = {"TV": ["TV/E01.mkv", "TV/E02.mkv", "TV/E01.srt"]}
    res = _plan(dirs, strm={"TV/E01.mkv"})
    assert res["plans"] == []
    assert res["skipped"]["TV"] == "missing_strm"


def test_root_sidecars_wait_for_all_subtree_videos():
    """Covers AE5: 根目录非视频文件等整棵子树视频全部确认后才清理。"""
    dirs = {
        "": ["poster.jpg", "tvshow.nfo"],
        "Season 01": ["Season 01/E01.mkv"],
        "Season 02": ["Season 02/E01.mkv"],
    }
    res = _plan(dirs, strm={"Season 01/E01.mkv"})
    assert res["plans"] == [{"dir": "Season 01", "files": ["Season 01/E01.mkv"]}]
    assert res["skipped"][""] == "missing_strm"
    assert res["skipped"]["Season 02"] == "missing_strm"

    res2 = _plan(dirs, strm={"Season 01/E01.mkv", "Season 02/E01.mkv"})
    by_dir = {p["dir"]: p["files"] for p in res2["plans"]}
    assert by_dir[""] == ["poster.jpg", "tvshow.nfo"]
    assert by_dir["Season 01"] == ["Season 01/E01.mkv"]


def test_root_sidecars_wait_for_blocked_subtree_video():
    dirs = {"": ["poster.jpg"], "Season 01": ["Season 01/E01.mkv"]}
    res = _plan(dirs, strm={"Season 01/E01.mkv"}, blocked={"Season 01/E01.mkv"})
    assert res["plans"] == []
    assert res["skipped"][""] == "blocked_key"
    assert res["skipped"]["Season 01"] == "blocked_key"


def test_root_sidecars_wait_for_unstable_subtree_video():
    dirs = {"": ["poster.jpg"], "Season 01": ["Season 01/E01.mkv"]}
    res = _plan(dirs, strm={"Season 01/E01.mkv"},
                stable={"Season 01/E01.mkv": 9999.0})
    assert res["plans"] == []
    assert res["skipped"][""] == "unstable"


def test_root_sidecars_wait_for_unsafe_subtree_file():
    dirs = {"": ["poster.jpg"], "Season 01": ["Season 01/E01.mkv"]}
    res = _plan(dirs, strm={"Season 01/E01.mkv"},
                unsafe={"Season 01/E01.mkv"})
    assert res["plans"] == []
    assert res["skipped"][""] == "unsafe_path"


def test_directory_without_any_video_never_cleaned():
    dirs = {"空目录": ["空目录/readme.txt"]}
    res = _plan(dirs)
    assert res["plans"] == []
    assert res["skipped"]["空目录"] == "no_videos"


def test_ignored_video_blocks_directory():
    """Covers AE6: 目录内视频命中忽略规则 → 不清理。"""
    dirs = {"TV": ["TV/E01.mkv"]}
    res = _plan(dirs, strm={"TV/E01.mkv"}, ignored={"TV/E01.mkv"})
    assert res["plans"] == []
    assert res["skipped"]["TV"] == "ignored_video"


def test_blocked_key_blocks_directory():
    dirs = {"TV": ["TV/E01.mkv", "TV/E01.srt"]}
    res = _plan(dirs, strm={"TV/E01.mkv"}, blocked={"TV/E01.srt"})
    assert res["plans"] == []
    assert res["skipped"]["TV"] == "blocked_key"


def test_unstable_file_blocks_directory():
    dirs = {"TV": ["TV/E01.mkv"]}
    res = _plan(dirs, strm={"TV/E01.mkv"}, stable={"TV/E01.mkv": 9999.0}, now=10000.0, quiet=3600.0)
    assert res["plans"] == []
    assert res["skipped"]["TV"] == "unstable"


def test_unsafe_path_blocks_directory():
    """Covers AE7: 符号链接/越界路径不进入删除列表。"""
    dirs = {"TV": ["TV/E01.mkv", "TV/link.srt"]}
    res = _plan(dirs, strm={"TV/E01.mkv"}, unsafe={"TV/link.srt"})
    assert res["plans"] == []
    assert res["skipped"]["TV"] == "unsafe_path"


def test_cleanup_disabled_or_missing_strm_dir_returns_empty_plan():
    assert cleanup.pair_cleanup_enabled({"cleanup_source": False, "strm_dir": "/strm"}) is False
    assert cleanup.pair_cleanup_enabled({"cleanup_source": True, "strm_dir": "  "}) is False
    assert cleanup.pair_cleanup_enabled({"cleanup_source": True, "strm_dir": "/strm"}) is True
    dirs = {"TV": ["TV/E01.mkv"]}
    res = cleanup.plan_cleanup(
        {}, video_exts=("mkv",), strm_exists=lambda _: True,
        key_blocked=lambda _: False, is_ignored=lambda _: False,
    )
    assert res == {"plans": [], "skipped": {}}
