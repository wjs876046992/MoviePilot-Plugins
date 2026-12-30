---
title: P115StrmHelper 升级 p115client 到 0.0.9.8.x（移除临时钉版）- Plan
type: feat
date: 2026-12-31
topic: p115strmhelper-p115client-upgrade
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# P115StrmHelper 升级 p115client 到 0.0.9.8.x（移除临时钉版）- Plan

## Goal Capsule

- **Objective:** 把 P115StrmHelper 依赖的 `p115client` 从 `0.0.9.7.8.3` 升级到 `0.0.9.8.8.4`，从根上消除「`p115client 0.0.9.7.8.3` 用 `concurrenttools.run_as_thread`、新镜像装到 `python-concurrenttools 0.2.3+` 后导入失败」的问题，删除 `python-concurrenttools==0.1.9` / `python-download==0.0.4.1` 两行临时钉版，并随正式版 `3.5.1` 发布到市场、部署到 NAS。
- **Means:** 更新 `plugins.v3/p115strmhelper/pyproject.toml` 与 `wheels/` 离线 wheel 集合，更新依赖契约测试与文档，五处版本字段升到 `3.5.1`，推送触发 `Plugin Release` 发市场，再走 NAS `local_plugins` 的 git 同步 + touch 热重载部署。
- **Product authority:** 用户 2026-12-31 确认：直接升级 p115client 而不是继续钉版；按正式版 3.5.1 发市场并部署。
- **Stop conditions:** 若升级后插件在真实后端无法导入或关键功能冒烟失败（life 事件 / 离线下载 / 分享转存 / strm 生成），停止并回报；若 `uv` 依赖解析无法在离线 wheels 下满足，停止并回报。
- **Execution profile:** 先计划再实现；实现与文档同批提交；正式版按仓库流程构建 `dist/`、过门禁、发市场、部署 NAS。

## UI Design（先定界面）

本次无用户可见界面改动：配置页 / 看板字段、文案、布局均不变，只升级依赖并删除不再需要的钉版约束。版本号 `3.5.1` 在插件加载日志中体现。

## Product Contract

### Summary

将 `P115StrmHelper` 的 `p115client` 升级到 `0.0.9.8.8.4`（0.0.9.8.x 起改用 `concurrenttools.run_in_thread`，不再依赖被 0.2.3 移除的 `run_as_thread`），删除 `python-concurrenttools==0.1.9` 与 `python-download==0.0.4.1` 两条临时钉版，更新插件自带离线 wheels 与依赖契约测试，版本升至 `3.5.1` 并正式发布。

### Problem Frame

- 2026-12-30 两次线上故障（08:24 与 22:13）：新镜像 venv 装到 `python-concurrenttools 0.2.3.1` + `python-download 0.0.4.2`，而插件锁定的 `p115client==0.0.9.7.8.3` 在 `tool/iterdir.py` 仍 `from concurrenttools import run_as_thread`，插件加载失败。
- 临时方案是钉死 `python-concurrenttools==0.1.9` + `python-download==0.0.4.1`（必须成对），但该修复只是 alpha（版本仍 3.5.0），容器更新从旧插件备份恢复后丢失，再次触发故障。
- `p115client` 0.0.9.8.x 已改用 `run_in_thread`，其元数据要求 `python-concurrenttools>=0.2.3.1`、`python-download>=0.0.4.2`；升级后两行钉版不再需要，也消除备份/市场包漂移隐患。

### Requirements

- R1. `plugins.v3/p115strmhelper/pyproject.toml` 的 `p115client` 升级为 `p115client==0.0.9.8.8.4`，删除 `python-concurrenttools==0.1.9`、`python-download==0.0.4.1` 两行钉版及其注释。
- R2. `wheels/` 中移除 `p115client-0.0.9.7.8.3` wheel，加入 `p115client-0.0.9.8.8.4` wheel；同步补齐/升级 0.0.9.8.8.4 所需的离线 wheel（至少 `python_concurrenttools-0.2.3.1`、`python_download-0.0.4.2`、`python_asynctools-0.2.3.1`、`python_iterutils-0.3.3`、`python_httpfile-0.0.6.6`、`ed2k-0.0.3`、`magnet2torrent-1.2.1`、`p115ecdhcipher-0.0.4`、`p115rsacipher-0.0.3`、`torrent_tool-0.0.5`、`rich` 等）；确认无用的旧 wheel（如 `p115cipher`、`id2dirnode`）可移除，但不得删掉仍被传递依赖引用的 wheel。
- R3. `tests/v3/p115strmhelper/test_dependency_manifest.py` 更新：`p115client` 精确锁定且 `>=0.0.9.8`；移除/改写临时钉版断言为「不再声明 `python-concurrenttools` / `python-download` 钉版」；wheel 来源与文件存在断言保持。
- R4. 版本升到 `3.5.1`：`__init__.py` 的 `plugin_version`、`version.py` 的 `VERSION`、`package.json` 的 `version`、`package.v3.json` 的 `version` 与新增 `history.v3.5.1`（面向市场的 release notes）。
- R5. 文档更新：`plugins.v3/p115strmhelper/README.md` 依赖说明、`DEVELOPMENT.md` 新增 2026-12-31 升级记录并更新 2026-12-30 钉版段落的「未来检查项」、`docs/Development_Log.md` 对应遗留项收尾。
- R6. 验证插件在真实后端（NAS mp3 容器）可导入并正常加载 `3.5.1`，依赖版本为 `p115client 0.0.9.8.8.4` + `python-concurrenttools 0.2.3.1` + `python-download 0.0.4.2`（或满足约束的更新版本），无 `run_as_thread` 类报错。
- R7. 正式发布 `P115StrmHelper_v3.5.1` 到 fork 仓库 Release（非草稿/非预发布），并同步部署到 NAS `local_plugins`。

### Key Decisions

- **升级 p115client 到最新 0.0.9.8.8.4**（而非停留在 0.0.9.8 系列早期版本）：PyPI 最新版本；`0.0.9.8.x` 全部改用 `run_in_thread`；所需传递依赖均为 `py3-none-any` wheel，可离线打包。
- **正式版 3.5.1**（用户选择）：让修复进入市场包与插件备份，避免 alpha 修复在容器更新时被旧备份覆盖。
- **不修改 p115client 上游或本地打补丁**：只通过依赖清单升级，不做 vendor patch。

### Acceptance Examples

- AE1. 新镜像 venv 只有最新 `concurrenttools 0.2.3+` / `python-download 0.0.4.2` 时，启动依赖安装按新清单装上 `p115client 0.0.9.8.8.4`，插件加载成功、无 `ImportError`。
- AE2. 容器内 `import p115client` 成功，`P115Client`、`tool.life`、`tool.iterdir`、`tool.fs_files`、`tool.attr`、`tool.iter_nodes`、`tool.clouddownload` 等插件使用的模块与符号均可导入。
- AE3. 版本门禁 `CHECK_STRICT_PLUGINS=p115strmhelper` 通过，五处版本一致为 `3.5.1`。

### Scope Boundaries

- 不做：插件业务逻辑重构、UI 改动、`p115client` 新功能接入、上游 `DDSRem-Dev/MoviePilot-Plugins` 的其他文件同步（已核对上游当前仍为 `p115client==0.0.9.7.8.3`，无更新可同步）。
- 不做：RSync115Sync 等其他插件的依赖调整。

### Dependencies / Assumptions

- 假设 `p115client 0.0.9.8.8.4` 与插件当前使用的 API 兼容；已静态核对：插件引用的符号均存在，未使用已移除的 `P115Client.fs_files_*` / `dir_getid` / `iter_nodes_by_label*` 等接口；签名变化均为新增可选参数。仍需真实后端冒烟确认。
- 假设 PyPI 可访问以拉取新 wheel；新依赖均为纯 Python `py3-none-any` wheel。
- 宿主 `mp3` 容器当前 venv 已装 `p115client 0.0.9.7.8.3` + 钉版 `0.1.9/0.0.4.1`，升级部署时会重新安装依赖。

### Sources / Research

- `plugins.v3/p115strmhelper/pyproject.toml`（当前钉版两行）
- `plugins.v3/p115strmhelper/wheels/`（104 个 wheel，含 `p115client-0.0.9.7.8.3-py3-none-any.whl` 与旧 `concurrenttools 0.1.9` / `download 0.0.4.1`）
- `tests/v3/p115strmhelper/test_dependency_manifest.py`、`test_version_sync.py`
- `plugins.v3/p115strmhelper/DEVELOPMENT.md` 第 349-353 行（2026-12-30 钉版记录与未来检查项）
- `plugins.v3/p115strmhelper/README.md` 第 54-62 行（依赖说明）
- `docs/Development_Log.md` 第 62-71 行
- PyPI 元数据：`p115client 0.0.9.8.8.4` requires `python-concurrenttools>=0.2.3.1`、`python-download>=0.0.4.2`、`python-asynctools>=0.2.3.1`、`python-iterutils>=0.3.3`、`python-httpfile>=0.0.6.6`、`ed2k>=0.0.3` 等 40 项依赖；新增 `magnet2torrent`、`p115ecdhcipher`、`p115rsacipher`、`torrent_tool`、`qrcode`、`rich`、`yarl`。
- NAS `mp3` 容器 `/opt/venv`：`p115client 0.0.9.7.8.3`、`python-concurrenttools 0.1.9`、`python-download 0.0.4.1`；`rich` 未安装，`qrcode`/`yarl`/`filelock` 已安装。

## Planning Contract

### Key Technical Decisions

- KTD1. 目标版本 `p115client==0.0.9.8.8.4`。
- KTD2. 不再在清单声明 `python-concurrenttools` / `python-download`；由 `p115client` 元数据约束（`>=0.2.3.1` / `>=0.0.4.2`）决定下限，不设上界（避免再次人为钉版）。
- KTD3. `wheels/` 仍作为离线/`--find-links` 兜底：加入新版依赖 wheel；确认被新依赖树移除的旧 wheel（`p115cipher`、`id2dirnode` 等）后才删除。
- KTD4. 版本按正式版 `3.5.1`，五处字段同步；P115StrmHelper 为 Vue 模式（`get_render_mode` 返回 `("vue", "dist/assets")`），但本次不改 `src/`，版本号不在 Config.vue 中显示，`dist/` 无需重建；仍跑联邦 CSS 门禁确认。
- KTD5. 部署走 `local_plugins` git 同步 + touch 热重载；避免直接改容器文件、避免无授权重启。

### High-Level Technical Design

1. 清单与 wheels：替换 `p115client` 与相关传递依赖 wheel；`pyproject.toml` 删除两行钉版并升级 `p115client` 版本。
2. 测试：更新依赖契约测试与版本同步测试预期。
3. 版本与发布：五处版本字段升 `3.5.1`，写 `history.v3.5.1`，推送触发 `Plugin Release`。
4. 文档：README / DEVELOPMENT / Development_Log 同步记录。
5. 部署验证：NAS `local_plugins` 拉取 `3.5.1` 并 touch，观察依赖安装与插件加载日志，确认无报错。

### Assumptions

- 升级后无需改动插件业务代码；若真实后端冒烟发现 API 不兼容，再按新问题另立修复（记录进本计划执行记录）。
- 市场 Release 触发流程与既有 `release.yml` 一致（push `package*.json` 触发）。

### System-Wide Impact

- 共享 Python 环境：升级后 `p115client` 被替换，`python-concurrenttools`/`python-download` 回到最新；其他插件如依赖 `concurrenttools 0.1.9` 行为需留意（当前其他插件未钉版，检查是否受影响）。
- 市场索引：`package.v3.json` 变更会触发 Release 工作流，需验证成功。

## Implementation Units

### U1. 更新依赖清单与离线 wheels

- **Files:** `plugins.v3/p115strmhelper/pyproject.toml`、`plugins.v3/p115strmhelper/wheels/*`
- **Work:**
  - `pyproject.toml`：`p115client==0.0.9.8.8.4`；删除两行钉版及注释。
  - `wheels/`：下载并加入 `p115client-0.0.9.8.8.4-py3-none-any.whl` 及新依赖/升级依赖 wheel（`python_concurrenttools-0.2.3.1`、`python_download-0.0.4.2`、`python_asynctools-0.2.3.1`、`python_iterutils-0.3.3`、`python_httpfile-0.0.6.6`、`ed2k-0.0.3`、`magnet2torrent-1.2.1`、`p115ecdhcipher-0.0.4`、`p115rsacipher-0.0.3`、`torrent_tool-0.0.5`、`rich` 等）；删除 `p115client-0.0.9.7.8.3`、旧版 `python_concurrenttools-0.1.9`、`python_download-0.0.4.1`、`python_asynctools-0.2.2`、`python_iterutils-0.3.1.1`、`python_httpfile-0.0.6.3`、`ed2k-0.0.2.2` 等已被新版替代的 wheel；按新依赖树核对旧 wheel（`p115cipher`、`id2dirnode`）是否仍需要。
- **Verify:** `python3 -m compileall` 无关；用 `uv` 离线解析验证清单可满足（见 Verification Contract）。

### U2. 更新依赖契约与版本测试

- **Files:** `tests/v3/p115strmhelper/test_dependency_manifest.py`、`tests/v3/p115strmhelper/test_version_sync.py`（如需）
- **Work:** 更新钉版断言：断言无 `python-concurrenttools` / `python-download` 声明；`p115client` 精确锁 `0.0.9.8.8.4` 且 `>=0.0.9.8`；版本测试覆盖 `3.5.1`。
- **Verify:** `--noconftest` 跑上述测试通过。

### U3. 版本升到 3.5.1 与索引 history

- **Files:** `plugins.v3/p115strmhelper/__init__.py`、`plugins.v3/p115strmhelper/version.py`、`plugins.v3/p115strmhelper/package.json`、`package.v3.json`
- **Work:** 四处版本改 `3.5.1`；`package.v3.json` 的 `P115StrmHelper.version = "3.5.1"`，`history` 顶部新增 `v3.5.1`（市场说明：升级 p115client 修复依赖兼容问题）。
- **Verify:** `CHECK_STRICT_PLUGINS=p115strmhelper python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json` 通过；`test_version_sync.py` 通过。

### U4. 文档与开发日志

- **Files:** `plugins.v3/p115strmhelper/README.md`、`plugins.v3/p115strmhelper/DEVELOPMENT.md`、`docs/Development_Log.md`
- **Work:** README 依赖说明更新为 `p115client==0.0.9.8.8.4`、无钉版；DEVELOPMENT 新增 2026-12-31 升级记录，并更新 2026-12-30 段落的未来检查项为「已完成」；Development_Log 收尾钉版遗留项。
- **Verify:** 文档与源码清单一致（人工核对 + `git diff --check`）。

### U5. 门禁、提交、发布与 NAS 部署

- **Files:** git 提交、`package.v3.json` 触发发布、NAS `local_plugins`
- **Work:**
  - 跑完整门禁：编译、空白检查、联邦 CSS 门禁、版本门禁、依赖安装门禁（`scripts/check_v3_dependency_install.py --platform linux-x64`）、相关 pytest。
  - 提交（conventional commit，说明症状→根因→修法），推送 `origin main`。
  - 确认 `Plugin Release` 工作流成功、`P115StrmHelper_v3.5.1` Release 存在（`gh release view ... -R wjs876046992/MoviePilot-Plugins`）。
  - NAS：在 `local_plugins` 拉取 main，touch `plugins.v3/p115strmhelper/__init__.py` 触发本地同步 → 依赖安装 → 热重载；验证日志 `加载插件：P115StrmHelper 版本：3.5.1` 无报错，确认容器 venv 版本为 `p115client 0.0.9.8.8.4` + `python-concurrenttools 0.2.3.1` + `python-download 0.0.4.2`；观察日志无异常。
- **Verify:** 发布页与容器日志、`importlib.metadata` 版本核对。

## Verification Contract

- 静态：`python3 -m compileall plugins.v3/p115strmhelper`；`git diff --check`；`python3 .github/scripts/check_federation_css.py`。
- 版本：`CHECK_STRICT_PLUGINS=p115strmhelper python3 .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json`。
- 依赖清单测试：`uv run --with pytest pytest tests/v3/p115strmhelper/test_dependency_manifest.py tests/v3/p115strmhelper/test_version_sync.py --noconftest -q`。
- 依赖安装门禁：`uv run --no-project --python 3.14 python scripts/check_v3_dependency_install.py --platform linux-x64`（以及可选的 `--abi cp314`）。
- 真实后端：NAS `mp3` 容器加载日志出现 `加载插件：P115StrmHelper 版本：3.5.1` 且无 `ERROR`；`import p115client` 与插件 import 正常；依赖版本符合预期；Rsync115Sync 的「strm 助手未运行」告警不再出现。
- 发布：`gh release view P115StrmHelper_v3.5.1 -R wjs876046992/MoviePilot-Plugins` 非草稿/非预发布。

## Definition of Done

- 清单、wheels、测试、文档、五处版本字段全部更新并提交，推送后 Release `P115StrmHelper_v3.5.1` 已生成。
- NAS `mp3` 上 P115StrmHelper 3.5.1 加载成功、依赖为升级后的版本、日志无报错。
- 无遗留钉版引用（除文档历史记录中说明已移除）。
