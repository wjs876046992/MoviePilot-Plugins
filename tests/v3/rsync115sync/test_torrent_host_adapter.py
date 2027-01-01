"""
宿主接入适配层测试（无后端，用假 SDK 与假下载器服务）。
"""

import importlib.util
import sys
import types
from pathlib import Path

import pytest


def _strm_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        p = parent / "plugins.v3" / "rsync115sync" / "strm"
        if (p / "torrent_host.py").is_file():
            return p
    raise RuntimeError("strm dir not found")


_STRM = _strm_dir()
_PKG = "_rsync115sync_strm_host_test_pkg"


def _load_modules():
    if _PKG not in sys.modules:
        pkg = types.ModuleType(_PKG)
        pkg.__path__ = [str(_STRM)]
        sys.modules[_PKG] = pkg
    out = []
    for name in ("torrent_cleanup", "torrent_host"):
        full = f"{_PKG}.{name}"
        spec = importlib.util.spec_from_file_location(full, _STRM / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
        out.append(mod)
    return out


_logic, host = _load_modules()


class _Item:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _Page:
    def __init__(self, items, has_next=False):
        self.items = items
        self.has_next = has_next


class _FakeQueries:
    QuerySortField = types.SimpleNamespace(ID="id")
    QuerySortDirection = types.SimpleNamespace(ASC="asc", DESC="desc")

    class QuerySort:
        def __init__(self, field=None, direction=None):
            self.field = field
            self.direction = direction

    class QueryPageRequest:
        def __init__(self, page=1, count=50, sort=None):
            self.page = page
            self.count = count
            self.sort = sort

    class TransferHistoryFilter:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    def __init__(self, dest_items=None, hash_pages=None, error=None):
        self.dest_items = dest_items or []
        self.hash_pages = hash_pages or []
        self.error = error
        self.calls = []

    def list_transfer_history(self, filters=None, page=None):
        self.calls.append((filters, page))
        if self.error:
            raise self.error
        if getattr(filters, "dest", None) is not None:
            return _Page(list(self.dest_items))
        page_no = getattr(page, "page", 1)
        pages = self.hash_pages
        if page_no - 1 < len(pages):
            return _Page(list(pages[page_no - 1]), has_next=page_no < len(pages))
        return _Page([], has_next=False)


def _patch_queries(monkeypatch, fake):
    monkeypatch.setattr(host, "_queries", lambda: fake)


class _FakeInstance:
    def __init__(self, torrents=None, error=False, files=None, delete_ok=True,
                 delete_raises=False):
        self._torrents = torrents or []
        self._error = error
        self._files = files
        self._delete_ok = delete_ok
        self._delete_raises = delete_raises
        self.deleted = []

    def get_torrents(self, ids=None):
        return list(self._torrents), self._error

    def get_files(self, tid):
        return self._files

    def delete_torrents(self, delete_file=None, ids=None):
        if self._delete_raises:
            raise RuntimeError("boom")
        self.deleted.append((delete_file, list(ids or [])))
        return self._delete_ok


class _FakeHelper:
    def __init__(self, services=None, configs=None):
        self._services = services or {}
        self._configs = configs or {}

    def get_service(self, name=None, type_filter=None):
        return self._services.get(name)

    def get_configs(self):
        return self._configs


def _patch_helper(monkeypatch, fake):
    monkeypatch.setattr(host, "_downloader_helper", lambda: fake)


def test_find_hash_for_dest_returns_latest_success(monkeypatch):
    fake = _FakeQueries(dest_items=[
        _Item(download_hash="ABC123", downloader="QB", src="/media/TV/a.mkv",
              dest="/media/emby/TV/a.mkv", status=True)])
    _patch_queries(monkeypatch, fake)
    assert host.find_hash_for_dest("/media/emby/TV/a.mkv") == {
        "hash": "abc123", "downloader": "QB"}
    filters, page = fake.calls[0]
    assert filters.dest == "/media/emby/TV/a.mkv"
    assert filters.status is True
    assert page.count == 1


def test_find_hash_for_dest_no_record_returns_none(monkeypatch):
    _patch_queries(monkeypatch, _FakeQueries())
    assert host.find_hash_for_dest("/media/emby/TV/missing.mkv") is None
    _patch_queries(monkeypatch, _FakeQueries(dest_items=[_Item(download_hash="", downloader="")]))
    assert host.find_hash_for_dest("/media/emby/TV/x.mkv") is None


def test_find_hash_for_dest_propagates_query_failure(monkeypatch):
    _patch_queries(monkeypatch, _FakeQueries(error=RuntimeError("db down")))
    with pytest.raises(RuntimeError):
        host.find_hash_for_dest("/media/emby/TV/a.mkv")


def test_list_transfers_by_hash_paginates(monkeypatch):
    fake = _FakeQueries(hash_pages=[
        [_Item(src="/a", dest="/b")],
        [_Item(src="/c", dest="/d")],
    ])
    _patch_queries(monkeypatch, fake)
    assert host.list_transfers_by_hash("H1") == [
        {"src": "/a", "dest": "/b"}, {"src": "/c", "dest": "/d"}]


def test_resolve_video_entries_ok_with_path_mapping(monkeypatch):
    instance = _FakeInstance(
        torrents=[{"name": "Show", "save_path": "/downloads/TV"}],
        files=[{"name": "Show/e1.mkv"}, {"name": "Show/e1.srt"}, {"name": "Show/sample.mkv"}])
    helper = _FakeHelper(
        services={"QB": types.SimpleNamespace(instance=instance)},
        configs={"QB": types.SimpleNamespace(path_mapping=[("/media/TV", "/downloads/TV")])})
    _patch_helper(monkeypatch, helper)
    transfers = [{"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"}]
    result = host.resolve_video_entries("QB", "H1", transfers, {"mkv"})
    assert result["status"] == "ok"
    assert result["torrent_name"] == "Show"
    assert result["videos"] == [
        {"src": "/media/TV/Show/e1.mkv", "dest": "/media/emby/TV/Show/e1.mkv"},
        {"src": "/media/TV/Show/sample.mkv", "dest": None},
    ]


def test_resolve_video_entries_absent_and_unresolved(monkeypatch):
    instance = _FakeInstance(torrents=[])
    helper = _FakeHelper(services={"QB": types.SimpleNamespace(instance=instance)})
    _patch_helper(monkeypatch, helper)
    assert host.resolve_video_entries("QB", "H1", [], {"mkv"})["status"] == "absent"

    instance2 = _FakeInstance(
        torrents=[{"name": "T", "save_path": "/dl"}], files=None)
    _patch_helper(monkeypatch, _FakeHelper(
        services={"QB": types.SimpleNamespace(instance=instance2)}))
    assert host.resolve_video_entries("QB", "H1", [], {"mkv"})["status"] == "unresolved"


def test_resolve_video_entries_error_not_absent(monkeypatch):
    instance = _FakeInstance(torrents=[], error=True)
    _patch_helper(monkeypatch, _FakeHelper(
        services={"QB": types.SimpleNamespace(instance=instance)}))
    assert host.resolve_video_entries("QB", "H1", [], {"mkv"})["status"] == "error"

    _patch_helper(monkeypatch, _FakeHelper(services={}))
    result = host.resolve_video_entries("QB", "H1", [], {"mkv"})
    assert result["status"] == "error"
    assert "不存在" in result["error"]


def test_delete_torrent_outcomes(monkeypatch):
    inst = _FakeInstance(torrents=[{"name": "T"}])
    _patch_helper(monkeypatch, _FakeHelper(
        services={"QB": types.SimpleNamespace(instance=inst)}))
    assert host.delete_torrent("QB", "H1")["status"] == "deleted"
    assert inst.deleted == [(True, ["h1"])]

    inst2 = _FakeInstance(torrents=[])
    _patch_helper(monkeypatch, _FakeHelper(
        services={"QB": types.SimpleNamespace(instance=inst2)}))
    assert host.delete_torrent("QB", "H1")["status"] == "absent"

    inst3 = _FakeInstance(torrents=[{"name": "T"}], error=True)
    _patch_helper(monkeypatch, _FakeHelper(
        services={"QB": types.SimpleNamespace(instance=inst3)}))
    assert host.delete_torrent("QB", "H1")["status"] == "error"

    inst4 = _FakeInstance(torrents=[{"name": "T"}], delete_ok=False)
    _patch_helper(monkeypatch, _FakeHelper(
        services={"QB": types.SimpleNamespace(instance=inst4)}))
    assert host.delete_torrent("QB", "H1")["status"] == "error"

    inst5 = _FakeInstance(torrents=[{"name": "T"}], delete_raises=True)
    _patch_helper(monkeypatch, _FakeHelper(
        services={"QB": types.SimpleNamespace(instance=inst5)}))
    assert host.delete_torrent("QB", "H1")["status"] == "error"

    _patch_helper(monkeypatch, _FakeHelper(services={}))
    assert host.delete_torrent("QB", "H1")["status"] == "error"
