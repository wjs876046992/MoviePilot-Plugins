"""
配置页「同时删除 qb/tr 对应种子」开关与四态说明的静态契约测试（无后端）。
"""

import json
import re
from pathlib import Path


def _repo_root():
    for parent in Path(__file__).resolve().parents:
        if (parent / "package.v3.json").is_file():
            return parent
    raise RuntimeError("repo root not found")


ROOT = _repo_root()
PLUGIN = ROOT / "plugins.v3" / "rsync115sync"


def _config_vue():
    return (PLUGIN / "src" / "components" / "Config.vue").read_text(encoding="utf-8")


def test_pair_card_has_torrent_delete_checkbox_and_default_false():
    src = _config_vue()
    assert 'v-model="pair.delete_torrents"' in src
    assert "同时删除 qb/tr 对应种子" in src
    assert "delete_torrents: false" in src


def test_pair_card_renders_four_torrent_states():
    src = _config_vue()
    assert "关闭时不检查也不删除 qBittorrent / Transmission 里的对应种子。" in src
    assert "已开启，但未开启「确认成功后删除源文件」，不会删除种子。" in src
    assert "已开启，但未配置 strm 目录，不会删除种子。" in src
    assert "已启用：中转目录里该种子的全部视频都清理完后" in src


def test_torrent_states_live_inside_pair_card_template():
    src = _config_vue()
    body = src[src.find("<template>"):src.rfind("</template>")]
    card_start = body.find('class="pair-card')
    assert card_start > 0
    row_end = body.find("</v-row>", card_start)
    pos = body.find("已启用：中转目录里该种子的全部视频都清理完后")
    assert card_start < pos < row_end


def test_collapsed_warning_covers_torrent_switch():
    src = _config_vue()
    assert "pair.delete_torrents && (!pair.cleanup_source || !(pair.strm_dir || '').trim())" in src


def test_version_fields_are_aligned():
    init_src = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'plugin_version\s*=\s*"([^"]+)"', init_src)
    assert m
    version = m.group(1)
    assert version == "1.2.0"
    assert json.loads((PLUGIN / "package.json").read_text(encoding="utf-8"))["version"] == version
    assert f"v{version}" in _config_vue()
    idx = json.loads((ROOT / "package.v3.json").read_text(encoding="utf-8"))
    entry = idx["Rsync115Sync"]
    assert entry["version"] == version
    assert next(iter(entry["history"])) == f"v{version}"
