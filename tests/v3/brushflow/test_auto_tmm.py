"""站点刷流 V3 插件：自动 Torrent 管理开关单测。

覆盖任务配置字段 qb_auto_tmm 的默认值/读取/序列化，以及向 qBittorrent 添加种子后
按开关显式设置自动 Torrent 管理：开启、关闭、缺失 Hash、缺失客户端句柄、设置失败
和 Transmission 下载不受影响。
"""

import shutil
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock, patch

import pytest

from app.plugins.brushflow import BrushFlow, BrushTaskConfig
from app.plugins.brushflow.models import BrushTaskPayload


def _repo_root():
    """向上定位包含 plugins.v3/brushflow 的仓库根目录。"""
    for parent in Path(__file__).resolve().parents:
        if (parent / "plugins.v3" / "brushflow").is_dir():
            return parent
    raise RuntimeError("repo root not found")


PLUGIN_DIR = _repo_root() / "plugins.v3" / "brushflow"


def _make_task(config=None):
    """构造任务配置，固定标签避免依赖站点查询。"""
    return BrushTaskConfig(
        {
            "id": "auto-tmm-task",
            "name": "自动管理测试",
            "site_id": 1,
            "downloader": "qb",
            "tag": "刷流-测试",
            **(config or {}),
        }
    )


def _make_plugin(task):
    """构造不经过 __init__ 的 BrushFlow 实例，仅注入任务上下文所需状态。"""
    plugin = object.__new__(BrushFlow)
    plugin._task_configs = {task.id: task}
    plugin._task_locks = {}
    plugin._runtime = {}
    plugin._runtime_lock = threading.Lock()
    plugin._task_context = threading.local()
    plugin._task_context.task_id = task.id
    return plugin


def _make_torrent():
    """构造待下载种子替身。"""
    torrent = MagicMock()
    torrent.enclosure = "http://example.com/seed.torrent"
    torrent.site_proxy = False
    torrent.site_cookie = None
    torrent.site_ua = None
    torrent.site = 1
    torrent.title = "测试种子"
    return torrent


def _download_environment(plugin, downloader, *, downloader_type="qbittorrent"):
    """装配下载器与种子下载链替身。"""
    service = MagicMock()
    service.instance = downloader
    helper = MagicMock()
    helper.is_downloader.side_effect = lambda name, service=None: name == downloader_type
    download_chain = MagicMock()
    download_chain.return_value.download_torrent.return_value = (b"torrent-content", "", [])
    return (
        patch.object(type(plugin), "service_info", new_callable=PropertyMock, return_value=service),
        patch("app.plugins.brushflow.DownloaderHelper", return_value=helper),
        patch("app.plugins.brushflow.DownloadChain", download_chain),
    )


def test_payload_defaults_auto_tmm_off():
    """任务请求模型未传 qb_auto_tmm 时默认为 False。"""
    payload = BrushTaskPayload(name="自动管理测试", site_id=1, downloader="qb")
    assert payload.qb_auto_tmm is False


def test_payload_keeps_explicit_auto_tmm_true():
    """任务请求模型显式传入 qb_auto_tmm=True 时保留为 True。"""
    payload = BrushTaskPayload(name="自动管理测试", site_id=1, downloader="qb", qb_auto_tmm=True)
    assert payload.qb_auto_tmm is True


def test_task_config_defaults_auto_tmm_off():
    """旧任务配置缺少 qb_auto_tmm 时按关闭处理。"""
    task = _make_task()
    assert task.qb_auto_tmm is False
    assert task.to_dict()["qb_auto_tmm"] is False


def test_task_config_reads_auto_tmm_true():
    """任务配置显式开启 qb_auto_tmm 时读为 True 并随任务详情返回。"""
    task = _make_task({"qb_auto_tmm": True})
    assert task.qb_auto_tmm is True
    assert task.to_dict()["qb_auto_tmm"] is True


def test_qb_download_enables_auto_tmm_when_switch_on():
    """qBittorrent 任务开启开关时，添加种子后以启用方式设置自动 Torrent 管理。"""
    task = _make_task({"qb_auto_tmm": True})
    plugin = _make_plugin(task)
    downloader = MagicMock()
    downloader.add_torrent.return_value = True
    downloader.get_torrent_id_by_tag.return_value = "hash123"
    patches = _download_environment(plugin, downloader)

    with patches[0], patches[1], patches[2]:
        assert plugin._BrushFlow__download(_make_torrent()) == "hash123"

    downloader.qbc.torrents_set_auto_management.assert_called_once_with(
        enable=True,
        torrent_hashes=["hash123"],
    )


def test_qb_download_disables_auto_tmm_when_switch_off():
    """qBittorrent 任务关闭开关时，添加种子后仍以禁用方式设置自动 Torrent 管理。"""
    task = _make_task({"qb_auto_tmm": False})
    plugin = _make_plugin(task)
    downloader = MagicMock()
    downloader.add_torrent.return_value = True
    downloader.get_torrent_id_by_tag.return_value = "hash123"
    patches = _download_environment(plugin, downloader)

    with patches[0], patches[1], patches[2]:
        assert plugin._BrushFlow__download(_make_torrent()) == "hash123"

    downloader.qbc.torrents_set_auto_management.assert_called_once_with(
        enable=False,
        torrent_hashes=["hash123"],
    )


def test_qb_download_skips_auto_tmm_without_hash():
    """未取得种子 Hash 时不设置自动 Torrent 管理，并返回 None。"""
    task = _make_task({"qb_auto_tmm": True})
    plugin = _make_plugin(task)
    downloader = MagicMock()
    downloader.add_torrent.return_value = True
    downloader.get_torrent_id_by_tag.return_value = None
    patches = _download_environment(plugin, downloader)

    with patches[0], patches[1], patches[2]:
        assert plugin._BrushFlow__download(_make_torrent()) is None

    downloader.qbc.torrents_set_auto_management.assert_not_called()


def test_qb_download_skips_auto_tmm_without_client_handle():
    """下载器缺少 qBittorrent 客户端句柄时不抛异常，仍返回种子 Hash。"""
    task = _make_task({"qb_auto_tmm": True})
    plugin = _make_plugin(task)
    downloader = MagicMock()
    downloader.qbc = None
    downloader.add_torrent.return_value = True
    downloader.get_torrent_id_by_tag.return_value = "hash123"
    patches = _download_environment(plugin, downloader)

    with patches[0], patches[1], patches[2]:
        assert plugin._BrushFlow__download(_make_torrent()) == "hash123"


def test_qb_download_warns_when_auto_tmm_fails():
    """设置自动 Torrent 管理抛错时只记警告日志，仍返回种子 Hash。"""
    task = _make_task({"qb_auto_tmm": True})
    plugin = _make_plugin(task)
    downloader = MagicMock()
    downloader.add_torrent.return_value = True
    downloader.get_torrent_id_by_tag.return_value = "hash123"
    downloader.qbc.torrents_set_auto_management.side_effect = RuntimeError("qBittorrent 不可用")
    patches = _download_environment(plugin, downloader)

    with patch("app.plugins.brushflow.logger") as logger, patches[0], patches[1], patches[2]:
        assert plugin._BrushFlow__download(_make_torrent()) == "hash123"

    assert logger.warning.called
    assert "自动 Torrent 管理" in str(logger.warning.call_args)


def test_transmission_download_does_not_set_auto_tmm():
    """Transmission 下载路径不调用 qBittorrent 的自动管理接口。"""
    task = _make_task({"qb_auto_tmm": True})
    plugin = _make_plugin(task)
    added = MagicMock()
    added.hashString = "hashxyz"
    downloader = MagicMock()
    downloader.add_torrent.return_value = added
    patches = _download_environment(plugin, downloader, downloader_type="transmission")

    with patches[0], patches[1], patches[2]:
        assert plugin._BrushFlow__download(_make_torrent()) == "hashxyz"

    downloader.qbc.torrents_set_auto_management.assert_not_called()


def test_status_downloader_options_include_type():
    """状态接口的下载器选项带下载器类型，供前端判断是否 qBittorrent。"""
    plugin = object.__new__(BrushFlow)
    plugin._task_configs = {}
    plugin._enabled = True
    plugin._show_sidebar_nav = True
    helper = MagicMock()
    helper.get_configs.return_value = {
        "qb": SimpleNamespace(name="qb", type="qbittorrent"),
        "tr": SimpleNamespace(name="tr", type="transmission"),
    }

    with patch("app.plugins.brushflow.SitesHelper") as sites_helper, \
         patch("app.plugins.brushflow.DownloaderHelper", return_value=helper):
        sites_helper.return_value.get_indexers.return_value = []
        data = plugin._build_status_data()

    assert data["options"]["downloaders"] == [
        {"title": "qb", "value": "qb", "type": "qbittorrent"},
        {"title": "tr", "value": "tr", "type": "transmission"},
    ]


def _editor_source():
    """读取任务编辑器源码。"""
    return (PLUGIN_DIR / "src" / "components" / "TaskEditorDialog.vue").read_text(encoding="utf-8")


def test_editor_has_auto_tmm_switch_and_hints():
    """任务编辑器下载器适配区含开关、分类说明与未填分类警告。"""
    src = _editor_source()
    assert 'v-model="localTask.qb_auto_tmm"' in src
    assert "自动 Torrent 管理" in src
    assert "已开启但未填写 qBittorrent 分类：将使用 qBittorrent 默认保存路径。" in src
    assert "的保存路径管理新种子，任务「保存目录」不再生效。" in src


def test_editor_disables_switch_for_non_qbittorrent():
    """非 qBittorrent 下载器时开关置灰并显示仅 qBittorrent 生效。"""
    src = _editor_source()
    assert ':disabled="!isQbittorrent"' in src
    assert "仅 qBittorrent 下载器生效" in src
    assert "selected?.type === 'qbittorrent'" in src


def test_save_path_hint_lives_under_save_path_field():
    """首屏保存目录字段下方按 qb_auto_tmm 显示提示。"""
    src = _editor_source()
    field_start = src.find('<VTextField v-model="localTask.save_path"')
    hint_pos = src.find("自动 Torrent 管理已开启，此目录对本任务新种子不再生效")
    assert field_start > 0
    assert hint_pos > field_start
    assert hint_pos - field_start < 600
    assert 'v-if="localTask.qb_auto_tmm && isQbittorrent"' in src[field_start:hint_pos]


def test_task_defaults_and_normalize_keep_auto_tmm_boolean():
    """taskDefaults 含 qb_auto_tmm: false，normalizeTask 后保持布尔值。"""
    utils_path = PLUGIN_DIR / "src" / "utils.js"
    assert "qb_auto_tmm: false" in utils_path.read_text(encoding="utf-8")
    node = shutil.which("node")
    if node is None:
        pytest.skip("JS 行为测试需要 Node.js")
    script = '''
import assert from 'node:assert/strict';
const { taskDefaults, normalizeTask } = await import(process.argv[1]);
assert.equal(taskDefaults.qb_auto_tmm, false);
assert.equal(normalizeTask({ ...taskDefaults, qb_auto_tmm: true }).qb_auto_tmm, true);
assert.equal(normalizeTask({ ...taskDefaults, qb_auto_tmm: false }).qb_auto_tmm, false);
'''
    subprocess.run([node, "--input-type=module", "-e", script, utils_path.as_uri()], check=True)
