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


def test_pair_card_has_cleanup_checkbox_and_default_false():
    src = _config_vue()
    assert 'v-model="pair.cleanup_source"' in src
    assert "确认成功后删除源文件" in src
    assert "cleanup_source: false" in src


def test_pair_card_renders_four_cleanup_states():
    src = _config_vue()
    assert "关闭时不删除任何源文件。" in src
    assert "v-else-if=\"!(pair.src || '').trim()\"" in src
    assert "未填写本地源目录，清理配置无效" in src
    assert "v-else-if=\"!(pair.strm_dir || '').trim()\"" in src
    assert "未配置 strm 目录，清理不会生效。" in src
    assert "删除视频、字幕、nfo、图片等全部源文件" in src
    assert "跳过原因记录在插件日志" in src


def test_cleanup_warning_is_inside_pair_card_template():
    src = _config_vue()
    body = src[src.find("<template>"):src.rfind("</template>")]
    card_start = body.find('class="pair-card')
    assert card_start > 0
    row_end = body.find("</v-row>", card_start)
    warning_pos = body.find("未配置 strm 目录，清理不会生效。")
    assert card_start < warning_pos < row_end
    div_start = body.rfind("<div", card_start, warning_pos)
    assert div_start > 0
    assert "text-caption text-warning" in body[div_start:warning_pos]


def test_version_fields_are_aligned():
    init_src = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'plugin_version\s*=\s*"([^"]+)"', init_src)
    assert m
    version = m.group(1)
    assert json.loads((PLUGIN / "package.json").read_text(encoding="utf-8"))["version"] == version
    assert f"v{version}" in _config_vue()
    idx = json.loads((ROOT / "package.v3.json").read_text(encoding="utf-8"))
    entry = idx["Rsync115Sync"]
    assert entry["version"] == version
    assert next(iter(entry["history"])) == f"v{version}"
