<template>
  <div class="plugin-config h-100">
    <v-card class="config-main-card radius-lg" variant="flat">
      <!-- 顶部标题栏（固定吸顶） -->
      <v-card-item class="header-surface header-card-item card-pad-x py-4">
        <template #prepend>
          <div class="header-icon-box mr-3">
            <v-icon color="primary" size="22">mdi-cloud-sync</v-icon>
          </div>
        </template>
        <div>
          <v-card-title class="text-subtitle-1 font-weight-bold pa-0 d-flex align-center">
            115 网盘同步配置
            <v-chip size="x-small" color="primary" variant="tonal" class="ml-2 font-weight-bold">v1.2.0</v-chip>
          </v-card-title>
          <div class="header-subtitle text-caption text-medium-emphasis">按场景选好目录就能跑；高级参数在下方「详细设置」按需展开</div>
        </div>
        <template #append>
          <v-btn icon variant="text" size="small" class="radius-sm close-btn" @click="notifyClose">
            <v-icon size="18">mdi-close</v-icon>
            <v-tooltip activator="parent" location="bottom">关闭配置</v-tooltip>
          </v-btn>
        </template>
      </v-card-item>

      <!-- 保存成功/失败提示：固定悬浮在视口顶部，不随表单滚动 -->
      <Teleport to="body">
        <div v-if="successMessage || error" class="config-toast" role="status" aria-live="polite">
          <v-alert v-if="successMessage" type="success" variant="tonal" class="radius-sm mb-2" closable @click:close="successMessage = null">
            {{ successMessage }}
          </v-alert>
          <v-alert v-if="error" type="error" variant="tonal" class="radius-sm mb-2" closable @click:close="error = null">
            {{ error }}
          </v-alert>
        </div>
      </Teleport>

      <!-- 表单主体 -->
      <v-card-text class="config-body card-pad-x py-4 overflow-y-auto">
        <!-- 首屏 1：启用同步助手 -->
        <div class="settings-group-card radius-lg overflow-hidden mb-4">
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3">
            <div>
              <div class="font-weight-bold text-body-2">启用同步助手</div>
              <div class="text-caption text-medium-emphasis">总开关：关闭后定时轮询、Webhook 入库与源端扫描都不运行</div>
            </div>
            <v-switch v-model="config.enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>
        </div>

        <!-- 首屏 2：同步目录映射对（Tab + 左右滑动） -->
        <div class="section-header d-flex align-center justify-space-between mb-2">
          <div class="font-weight-bold text-subtitle-2 d-flex align-center">
            <v-icon size="18" color="primary" class="mr-1">mdi-folder-swap-outline</v-icon>
            同步目录映射对 ({{ config.sync_pairs.length }})
          </div>
          <v-btn size="small" variant="tonal" color="primary" radius-sm @click="addPair">
            <v-icon start size="16">mdi-plus</v-icon>
            添加目录映射
          </v-btn>
        </div>

        <div v-if="config.sync_pairs.length" class="mb-4">
          <!-- Tab + 左右滑动切换：一次只显示一个映射卡片，映射多时不再长滚动 -->
          <v-tabs v-model="activePairIndex" color="primary" density="compact" show-arrows="always" class="mb-2 mapping-tabs">
            <v-tab v-for="(pair, idx) in config.sync_pairs" :key="idx" :value="idx">
              <span class="pair-tab-label">{{ pairTabLabel(pair, idx) }}</span>
            </v-tab>
          </v-tabs>
          <v-window v-model="activePairIndex">
            <v-window-item v-for="(pair, idx) in config.sync_pairs" :key="idx" :value="idx">
              <div class="pair-card radius-lg pa-4">
                <div class="d-flex align-center justify-space-between mb-3">
                  <span class="font-weight-bold text-body-2 text-primary">映射任务 #{{ idx + 1 }}</span>
                  <v-btn icon size="x-small" variant="text" color="error" @click="removePair(idx)">
                    <v-icon size="18">mdi-trash-can-outline</v-icon>
                  </v-btn>
                </div>

                <v-row density="compact">
                  <!-- 首屏可见：备注 / 源 / 目标 / 映射场景 -->
                  <v-col cols="12" sm="4">
                    <div class="stacked-label text-caption text-medium-emphasis">任务备注名称</div>
                    <v-text-field v-model="pair.name" variant="outlined" density="compact" placeholder="例如：电影/电视剧" hint="用于清单前缀，建议用短名" persistent-hint></v-text-field>
                  </v-col>
                  <v-col cols="12" sm="4">
                    <div class="stacked-label text-caption text-medium-emphasis">本地源目录</div>
                    <v-text-field v-model="pair.src" variant="outlined" density="compact" placeholder="/volume3/HomeTheater/emby/TV" hint="容器内可访问的路径"></v-text-field>
                  </v-col>
                  <v-col cols="12" sm="4">
                    <div class="stacked-label text-caption text-medium-emphasis">CD2 挂载 115 目录</div>
                    <v-text-field v-model="pair.dest" variant="outlined" density="compact" placeholder="/volume2/CloudNAS/115/TV" hint="CD2 挂载点下对应目录"></v-text-field>
                  </v-col>
                  <v-col cols="12">
                    <div class="font-weight-bold text-body-2 mb-1">映射场景</div>
                    <v-select
                      :model-value="presetOf(pair)"
                      :items="sceneItems"
                      variant="outlined"
                      density="compact"
                      hide-details
                      class="mb-1"
                      @update:model-value="applyPreset(pair, $event)"
                    ></v-select>
                    <div class="text-caption text-medium-emphasis">{{ presetComboText(pair) }}</div>
                  </v-col>

                  <!-- 更多映射设置：按 __uid 控制展开（v-show 保留 DOM） -->
                  <v-col cols="12" class="pt-1 pb-0">
                    <v-btn size="x-small" variant="text" color="primary" radius-sm @click="togglePairExpanded(pair)">
                      <v-icon start size="14">{{ isPairExpanded(pair) ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
                      {{ isPairExpanded(pair) ? '收起更多映射设置' : '更多映射设置（strm 目录 / 网盘目录 / 文件类型）' }}
                    </v-btn>
                  </v-col>
                  <v-col v-show="isPairExpanded(pair)" cols="12" class="pair-more-settings pt-0">
                    <div class="settings-group-card radius-sm pa-3">
                      <v-row density="compact">
                        <v-col cols="12" sm="6">
                          <div class="stacked-label text-caption text-medium-emphasis">
                            <template v-if="pairSceneOf(pair) === 'staging'">strm 目录（必填：清理确认依据，确认 .strm 生成后删除源文件）</template>
                            <template v-else-if="pairSceneOf(pair) === 'sidecar'">strm 目录（建议填写：刮削伴生文件的复制目标）</template>
                            <template v-else>strm 目录（可选，用于上传结果交叉验证 / 刮削文件复制目标）</template>
                          </div>
                          <v-text-field
                            v-model="pair.strm_dir"
                            variant="outlined"
                            density="compact"
                            placeholder="例如 /vol1/strm/TV —— 留空则不启用该映射的验证"></v-text-field>
                        </v-col>
                        <v-col cols="12" sm="6">
                          <div class="stacked-label text-caption text-medium-emphasis">网盘目录（可选，仅「先尝试生成 strm」需要）</div>
                          <v-text-field
                            v-model="pair.pan_dir"
                            variant="outlined"
                            density="compact"
                            placeholder="例如 /HomeTheater/TV —— 填 115 网盘里的真实路径，留空则该映射不支持补生成"></v-text-field>
                        </v-col>
                        <v-col cols="12">
                          <v-checkbox v-model="pair.all_ext" label="同步所有文件类型（含 nfo、图片等）" density="compact" hide-details color="primary"></v-checkbox>
                        </v-col>
                        <v-col cols="12">
                          <v-checkbox v-model="pair.cleanup_source" label="确认成功后删除源文件（释放本地空间）" density="compact" hide-details color="primary"></v-checkbox>
                          <div v-if="!pair.cleanup_source" class="text-caption text-medium-emphasis mt-1">
                            关闭时不删除任何源文件。
                          </div>
                          <div v-else-if="!(pair.src || '').trim()" class="text-caption text-warning d-flex align-center mt-1">
                            <v-icon size="14" color="warning" class="mr-1">mdi-alert-outline</v-icon>
                            <span>未填写本地源目录，清理配置无效，不会删除任何文件。</span>
                          </div>
                          <div v-else-if="!(pair.strm_dir || '').trim()" class="text-caption text-warning d-flex align-center mt-1">
                            <v-icon size="14" color="warning" class="mr-1">mdi-alert-outline</v-icon>
                            <span>未配置 strm 目录，清理不会生效。</span>
                          </div>
                          <div v-else class="text-caption text-medium-emphasis mt-1">
                            确认该目录下所有视频的 .strm 已生成后，删除视频、字幕、nfo、图片等全部源文件；跳过原因记录在插件日志。
                          </div>
                        </v-col>
                        <v-col cols="12">
                          <v-checkbox v-model="pair.delete_torrents" label="同时删除 qb/tr 对应种子" density="compact" hide-details color="primary"></v-checkbox>
                          <div v-if="!pair.delete_torrents" class="text-caption text-medium-emphasis mt-1">
                            关闭时不检查也不删除 qBittorrent / Transmission 里的对应种子。
                          </div>
                          <div v-else-if="!pair.cleanup_source" class="text-caption text-warning d-flex align-center mt-1">
                            <v-icon size="14" color="warning" class="mr-1">mdi-alert-outline</v-icon>
                            <span>已开启，但未开启「确认成功后删除源文件」，不会删除种子。</span>
                          </div>
                          <div v-else-if="!(pair.strm_dir || '').trim()" class="text-caption text-warning d-flex align-center mt-1">
                            <v-icon size="14" color="warning" class="mr-1">mdi-alert-outline</v-icon>
                            <span>已开启，但未配置 strm 目录，不会删除种子。</span>
                          </div>
                          <div v-else class="text-caption text-medium-emphasis mt-1">
                            已启用：中转目录里该种子的全部视频都清理完后，按整理历史删除下载器任务并删除数据；失败会在下一轮清理自动重试。
                          </div>
                        </v-col>
                        <v-col cols="12">
                          <v-checkbox v-model="pair.copy_sidecars" label="复制刮削伴生文件到 strm 目录" density="compact" hide-details color="primary"></v-checkbox>
                          <div v-if="!pair.copy_sidecars" class="text-caption text-medium-emphasis mt-1">
                            关闭时不会复制刮削产生的图片、nfo 与字幕到 strm 目录。
                          </div>
                          <div v-else-if="!(pair.src || '').trim()" class="text-caption text-warning d-flex align-center mt-1">
                            <v-icon size="14" color="warning" class="mr-1">mdi-alert-outline</v-icon>
                            <span>已开启，但未填写本地源目录，不会复制任何文件。</span>
                          </div>
                          <div v-else-if="!(pair.strm_dir || '').trim()" class="text-caption text-warning d-flex align-center mt-1">
                            <v-icon size="14" color="warning" class="mr-1">mdi-alert-outline</v-icon>
                            <span>已开启，但未配置 strm 目录，复制不会生效。</span>
                          </div>
                          <div v-else-if="!config.source_scan_enabled" class="text-caption text-warning d-flex align-center mt-1">
                            <v-icon size="14" color="warning" class="mr-1">mdi-alert-outline</v-icon>
                            <span>已开启，但「源端扫描入库」已关闭：复制跟随源端扫描执行，因此当前不会运行。</span>
                          </div>
                          <div v-else-if="sidecarPathOverlapReason(pair)" class="text-caption text-warning d-flex align-center mt-1">
                            <v-icon size="14" color="warning" class="mr-1">mdi-alert-outline</v-icon>
                            <span>{{ sidecarPathOverlapReason(pair) }}，复制会被跳过。</span>
                          </div>
                          <div v-else class="text-caption text-medium-emphasis mt-1">
                            已启用：跟随源端扫描把上方全局扩展名对应的文件按相对路径复制到 strm 目录，首次从当天 0 点开始，只增改不删除；失败会在下一轮重试，结果查看插件日志。
                            <div v-if="pair.cleanup_source" class="text-warning mt-1">
                              提示：本映射同时开启了「确认成功后删除源文件」。清理会在确认上传成功后删除源目录中的 nfo、图片和字幕，可能早于下一轮伴生文件复制执行，导致伴生文件未复制到 strm 目录；建议只开其中一项。
                            </div>
                          </div>
                        </v-col>
                      </v-row>
                    </div>
                  </v-col>
                  <v-col v-if="!isPairExpanded(pair) && ((pair.cleanup_source && !(pair.strm_dir || '').trim()) || (pair.copy_sidecars && !(pair.strm_dir || '').trim()))" cols="12">
                    <div class="text-caption text-warning">注意：已开启清理或伴生复制但未配置 strm 目录，请在「更多映射设置」中补填。</div>
                  </v-col>
                  <v-col v-if="!isPairExpanded(pair) && pair.delete_torrents && (!pair.cleanup_source || !(pair.strm_dir || '').trim())" cols="12">
                    <div class="text-caption text-warning">注意：已开启删除种子但未开启清理或未配置 strm 目录，请在「更多映射设置」中调整。</div>
                  </v-col>
                </v-row>
              </div>
            </v-window-item>
          </v-window>
        </div>
        <div v-else class="empty-hint-box text-center py-6 radius-lg mb-4 text-caption text-disabled">
          暂未配置任何目录映射，点击上方按钮添加你的本地媒体目录与 CD2 挂载路径
        </div>

        <!-- 首屏 3：.strm 生成方式（全局真正少数决策之一） -->
        <div class="settings-group-card radius-lg overflow-hidden mb-4">
          <div class="setting-row setting-row-stacked row-pad-x py-3">
            <div>
              <div class="font-weight-bold text-body-2">.strm 生成方式</div>
              <div class="text-caption text-medium-emphasis">决定谁来生成 .strm 指针文件；只影响补生成按钮与助手告警，不影响同步本身</div>
            </div>
            <v-select
              v-model="config.strm_generator"
              :items="[
                { title: 'P115StrmHelper（支持一键补生成）', value: 'p115' },
                { title: '外部工具（如 LitePan）', value: 'external' },
              ]"
              variant="outlined"
              density="compact"
              class="mt-2"
              hide-details
            ></v-select>
            <div v-if="config.strm_generator === 'external'" class="text-caption text-success mt-1">
              已选外部工具生成：.strm 出现后自动解除观察，不显示「助手未运行」告警，也不显示「先尝试生成 strm」按钮。
            </div>
            <div v-else class="text-caption text-medium-emphasis mt-1">
              已选 P115StrmHelper：支持看板「先尝试生成 strm」补生成与助手未运行提醒（补生成需在对应映射的「更多映射设置」中填写网盘目录）。
            </div>
            <div v-if="!config.strm_check_enabled" class="text-caption text-medium-emphasis mt-1">
              提示：「启用 strm 交叉验证」当前已关闭（在下方「详细设置 → strm 交叉验证与催办」中），此处仅记录生成方式选择。
            </div>
          </div>
        </div>

        <!-- 首屏 4：健康自检 -->
        <div class="settings-group-card radius-lg overflow-hidden mb-4">
          <div class="row-pad-x py-3">
            <div class="d-flex align-center justify-space-between flex-wrap ga-2">
              <div>
                <div class="font-weight-bold text-body-2">健康自检</div>
                <div class="text-caption text-medium-emphasis">检查运行环境（rsync、目录、CD2 挂载、Token）与参数合理性，只读不改配置</div>
              </div>
              <v-btn size="small" variant="tonal" color="primary" radius-sm :loading="healthLoading" :disabled="saving || preflighting || healthLoading" @click="runHealthCheck(false)">
                立即自检
              </v-btn>
            </div>
            <div class="mt-2">
              <v-chip v-if="!healthSummary" size="small" color="default" variant="tonal">尚未自检</v-chip>
              <v-chip v-else size="small" :color="overallChipColor(healthSummary.overall)" variant="tonal">
                {{ overallChipLabel(healthSummary.overall, healthSummary.counts) }}
              </v-chip>
              <span v-if="healthSummary && healthSummary.checked_at" class="text-caption text-medium-emphasis ml-2 wrap-anywhere">
                检查于 {{ formatCheckedTime(healthSummary.checked_at) }}
              </span>
            </div>
            <div v-if="healthItems.length" class="mt-3 d-flex flex-column ga-2">
              <div v-for="it in visibleHealthItems" :key="it.id" class="health-item-row radius-sm pa-2">
                <div class="d-flex align-start justify-space-between flex-wrap ga-2">
                  <div class="d-flex align-start ga-2" style="min-width: 0; flex: 1 1 auto;">
                    <v-checkbox
                      v-if="it.fix"
                      :model-value="selectedFixIds.has(it.id)"
                      density="compact"
                      hide-details
                      color="primary"
                      class="mt-n1"
                      @update:model-value="toggleFixSelection(it.id, $event)"
                    ></v-checkbox>
                    <div style="min-width: 0;">
                      <div class="text-body-2 font-weight-medium">
                        <span :class="healthLevelTextClass(it.level)">[{{ healthLevelLabel(it.level) }}]</span>
                        {{ it.title }}
                      </div>
                      <div class="text-caption text-medium-emphasis">{{ it.detail }}</div>
                    </div>
                  </div>
                  <v-btn v-if="it.group || it.pair_index !== null && it.pair_index !== undefined" size="x-small" variant="text" color="primary" @click="focusConfigTarget(it)">去修改</v-btn>
                </div>
              </div>
              <div v-if="fixableCount" class="d-flex align-center justify-space-between flex-wrap ga-2 mt-1">
                <span class="text-caption text-medium-emphasis">勾选建议不会立即保存，仅写入表单（下次点保存时生效）</span>
                <v-btn size="x-small" variant="tonal" color="primary" :disabled="selectedFixIds.size === 0" @click="applyCheckedSuggestions(healthItems)">应用选中建议</v-btn>
              </div>
            </div>
          </div>
        </div>

        <!-- 详细设置：六组默认折叠（v-show 保留 DOM 便于搜索） -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center mb-2 mt-4">
          <v-icon size="18" color="primary" class="mr-1">mdi-tune</v-icon>
          详细设置
          <span class="text-caption text-medium-emphasis font-weight-regular ml-2">默认收起，一般无需改动</span>
        </div>

        <!-- 组 1：入库通道与调度 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center justify-space-between mb-2 row-pad-x py-2 settings-group-card radius-lg cursor-pointer" @click="toggleGroup('ingest')">
          <span>入库通道与调度</span>
          <v-icon size="18">{{ openGroups.ingest ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
        </div>
        <div v-show="openGroups.ingest" class="settings-group-card settings-group-card--ingest radius-lg overflow-hidden mb-4">
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">源端扫描入库（主通道）</div>
              <div class="text-caption text-medium-emphasis">遍历本地源目录发现新入库（需总开关开启），不依赖外部通知</div>
            </div>
            <v-switch v-model="config.source_scan_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">Webhook 推送入库（启用入库监听）</div>
              <div class="text-caption text-medium-emphasis">只管 Webhook 推送那条路（需总开关开启），与源端扫描互不影响</div>
            </div>
            <v-switch v-model="config.listen_transfer" color="primary" inset hide-details density="compact"></v-switch>
          </div>
          <div class="row-pad-x pb-3">
            <CollapsibleNote title="怎么把入库推给本插件（Webhook）" class="mb-0">
              在发送端把地址指向平台 webhook 入口，并带上本插件的收件人标识：
              <br>
              <code class="wrap-anywhere">http://&lt;moviepilot地址&gt;:3001/api/v1/webhook/?token=&lt;API_TOKEN&gt;&amp;source=rsync115sync</code>
              <br>
              或请求头 <code>X-Webhook-Target: rsync115sync</code>。标识必须是 <code>rsync115sync</code>。
            </CollapsibleNote>
          </div>
          <div class="setting-row setting-row-stacked row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">源端扫描 Cron 规则</div>
              <div class="text-caption text-medium-emphasis">多久遍历一次本地源目录，默认每 30 分钟一次</div>
            </div>
            <v-text-field v-model="config.source_scan_cron" variant="outlined" density="compact" placeholder="*/30 * * * *" class="mt-2" hide-details></v-text-field>
          </div>
          <div class="setting-row setting-row-stacked row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">定时检查 Cron 规则</div>
              <div class="text-caption text-medium-emphasis">多久巡检一次上传到期文件，默认每 2 小时</div>
            </div>
            <v-text-field v-model="config.cron" variant="outlined" density="compact" placeholder="0 */2 * * *" class="mt-2" hide-details></v-text-field>
          </div>
          <div class="setting-row setting-row-stacked row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">入库冷却延迟时长 (小时)</div>
              <div class="text-caption text-medium-emphasis">留足字幕与刮削时间：建议 4~24 小时，0 为不等</div>
            </div>
            <v-text-field v-model.number="config.delay_hours" type="number" step="0.5" min="0" variant="outlined" density="compact" suffix="小时" class="mt-2 max-field" hide-details></v-text-field>
          </div>
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3">
            <div>
              <div class="font-weight-bold text-body-2">发送通知</div>
              <div class="text-caption text-medium-emphasis">同步结果与异常提醒推送开关，关闭不影响同步本身</div>
            </div>
            <v-switch v-model="config.notify" color="primary" inset hide-details density="compact"></v-switch>
          </div>
        </div>

        <!-- 组 2：限流与风控 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center justify-space-between mb-2 row-pad-x py-2 settings-group-card radius-lg cursor-pointer" @click="toggleGroup('rate')">
          <span>限流与风控</span>
          <v-icon size="18">{{ openGroups.rate ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
        </div>
        <div v-show="openGroups.rate" class="settings-group-card settings-group-card--rate radius-lg overflow-hidden mb-4">
          <div class="row-pad-x pt-3">
            <CollapsibleNote title="为什么需要限流？" class="mb-2">
              115 网盘按单位时间内的上传文件个数判断异常流量，小文件短时间集中上传容易触发风控。超出配额部分不会丢弃，下一个窗口自动继续。
            </CollapsibleNote>
          </div>
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">启用上传限流</div>
              <div class="text-caption text-medium-emphasis">按时间窗口限制上传文件数，防止 115 风控</div>
            </div>
            <v-switch v-model="config.rate_limit_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>
          <div v-if="config.rate_limit_enabled" class="row-pad-x py-2 batch-bar">
            <v-chip size="small" color="primary" variant="tonal" class="font-weight-bold">当前速率约 {{ effectiveRateText }}</v-chip>
            <div v-if="rateConfigWarnings.length" class="text-caption text-warning font-weight-medium mt-1">
              <div v-for="(w, i) in rateConfigWarnings" :key="i">⚠️ {{ w }}</div>
            </div>
          </div>
          <v-row density="compact" class="pa-3">
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">单批文件数上限</div>
              <v-text-field v-model.number="config.upload_batch_size" type="number" variant="outlined" density="compact" :disabled="!config.rate_limit_enabled" hint="建议 50~200，超出下轮再传"></v-text-field>
            </v-col>
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">单窗口上传文件数上限</div>
              <v-text-field v-model.number="config.upload_max_per_window" type="number" variant="outlined" density="compact" :disabled="!config.rate_limit_enabled" hint="建议 200~500，防风控主闸门"></v-text-field>
            </v-col>
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">限流窗口时长 (秒)</div>
              <v-text-field v-model.number="config.upload_window_secs" type="number" variant="outlined" density="compact" :disabled="!config.rate_limit_enabled" hint="建议 1800（30 分钟），不低于 300"></v-text-field>
            </v-col>
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">命中风控后退避时长 (秒)</div>
              <v-text-field v-model.number="config.backoff_secs" type="number" variant="outlined" density="compact" :disabled="!config.rate_limit_enabled" hint="建议 3600（1 小时）"></v-text-field>
            </v-col>
            <v-col cols="12">
              <div class="stacked-label text-caption text-medium-emphasis">风控特征关键词 (每行一条，命中即退避)</div>
              <v-textarea v-model="config.rate_limit_keywords" variant="outlined" density="compact" rows="3" :disabled="!config.rate_limit_enabled" hint="从错误输出匹配这些关键词并暂停上传"></v-textarea>
            </v-col>
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">全量校验冷却 (天)</div>
              <v-text-field v-model.number="config.force_cooldown_days" type="number" variant="outlined" density="compact" hint="建议 7 天，全量遍历请求量大勿频繁跑"></v-text-field>
            </v-col>
          </v-row>
        </div>

        <!-- 组 3：失败重试与超时 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center justify-space-between mb-2 row-pad-x py-2 settings-group-card radius-lg cursor-pointer" @click="toggleGroup('retry')">
          <span>失败重试与超时</span>
          <v-icon size="18">{{ openGroups.retry ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
        </div>
        <div v-show="openGroups.retry" class="settings-group-card settings-group-card--retry radius-lg overflow-hidden mb-4">
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">上传失败自动重试</div>
              <div class="text-caption text-medium-emphasis">传不上的文件最多自动重试 N 次，达上限停下并告警</div>
            </div>
            <v-switch v-model="config.auto_retry_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>
          <div v-if="config.auto_retry_enabled" class="row-pad-x pt-3">
            <v-row density="compact">
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">自动重试次数上限</div>
                <v-text-field v-model.number="config.auto_retry_limit" type="number" min="1" max="9" variant="outlined" density="compact" suffix="次" hint="建议 1~5 次，达到上限停止并告警"></v-text-field>
              </v-col>
            </v-row>
          </div>
          <div v-if="!config.auto_retry_enabled" class="text-caption text-medium-emphasis row-pad-x pb-2">
            当前未开启：失败的文件会一直自动重试，不停下来单独告警。
          </div>
          <v-row density="compact" class="pa-3">
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">rsync I/O 超时 (秒)</div>
              <v-text-field v-model.number="config.rsync_timeout" type="number" variant="outlined" density="compact" hint="建议 600 秒，网络中断快速失败"></v-text-field>
            </v-col>
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">单次任务最大超时 (秒)</div>
              <v-text-field v-model.number="config.task_timeout" type="number" variant="outlined" density="compact" hint="建议 3600 秒，超时长强制结束防僵死"></v-text-field>
            </v-col>
          </v-row>
        </div>

        <!-- 组 4：文件过滤与排除 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center justify-space-between mb-2 row-pad-x py-2 settings-group-card radius-lg cursor-pointer" @click="toggleGroup('filter')">
          <span>文件过滤与排除</span>
          <v-icon size="18">{{ openGroups.filter ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
        </div>
        <div v-show="openGroups.filter" class="settings-group-card settings-group-card--filter radius-lg overflow-hidden mb-4">
          <v-row density="compact" class="pa-3">
            <v-col cols="12">
              <div class="stacked-label text-caption text-medium-emphasis">同步的扩展名（逗号分隔，未开启「同步所有文件类型」时生效）</div>
              <v-textarea v-model="config.media_extensions" variant="outlined" density="compact" rows="3" hint="视频、字幕、音频扩展名白名单；开启同步所有文件类型的映射忽略它"></v-textarea>
            </v-col>
            <v-col cols="12">
              <div class="stacked-label text-caption text-medium-emphasis">排除文件与目录规则 (每行一条)</div>
              <v-textarea v-model="config.exclude_patterns" variant="outlined" density="compact" rows="3" hint="只作用于源端跳过，无法清理 115 上已有残留"></v-textarea>
            </v-col>
          </v-row>
        </div>

        <!-- 组 5：strm 交叉验证与催办 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center justify-space-between mb-2 row-pad-x py-2 settings-group-card radius-lg cursor-pointer" @click="toggleGroup('strm')">
          <span>strm 交叉验证与催办</span>
          <v-icon size="18">{{ openGroups.strm ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
        </div>
        <div v-show="openGroups.strm" class="settings-group-card settings-group-card--strm radius-lg overflow-hidden mb-4">
          <div class="row-pad-x pt-3">
            <CollapsibleNote title="strm 交叉验证的原理与处理顺序" class="mb-3">
              同步成功后文件进入观察期，到期仍未生成对应 .strm 即标记为「疑似上传异常」（纯本地检查，零 115 API）。
              观察期、扫描与删旧重传由本插件独立完成；仅「先尝试生成 strm」按钮在选 P115StrmHelper 时用到该助手。
            </CollapsibleNote>
            <div v-if="config.strm_generator !== 'external'" class="dep-split radius-sm mb-3">
              <div class="dep-split-row">
                <v-chip size="x-small" color="success" variant="tonal" class="font-weight-bold flex-shrink-0">本插件独立完成</v-chip>
                <span>观察期、主动扫描、疑似清单、忽略规则、删旧重传、状态通知</span>
              </div>
              <div class="dep-split-row">
                <v-chip size="x-small" color="info" variant="tonal" class="font-weight-bold flex-shrink-0">需要助手插件</v-chip>
                <span>仅「先尝试生成 strm」一项：由助手按网盘目录重新生成指针文件</span>
              </div>
            </div>
            <CollapsibleNote v-if="config.strm_generator !== 'external'" title="「先尝试生成 strm」的启用前提（两处都要配）" class="mb-3">
              <b>①</b> 映射的「更多映射设置」里填写「网盘目录」（115 网盘真实路径）；
              <b>②</b> 助手插件的「全量同步路径」中包含这个网盘路径，否则会提示路径匹配错误。
            </CollapsibleNote>
          </div>

          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">启用 strm 交叉验证</div>
              <div class="text-caption text-medium-emphasis">用 .strm 文件做上传结果独立见证；关闭后已有观察条目结清</div>
            </div>
            <v-switch v-model="config.strm_check_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>
          <div class="setting-row setting-row-stacked row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">观察宽限期（分钟）</div>
              <div class="text-caption text-medium-emphasis">建议 5~120 分钟；大文件多可调 30~60，太短易误报</div>
            </div>
            <v-text-field v-model.number="config.strm_grace_minutes" type="number" step="1" min="1" variant="outlined" density="compact" class="mt-2 max-field" hide-details></v-text-field>
          </div>
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">上传中文件不判疑似（查询 CD2 队列）</div>
              <div class="text-caption text-medium-emphasis">查询 CD2 队列保护正在上传的文件不被误判/删旧重传，需在下方填 Token</div>
            </div>
            <v-switch v-model="config.cd2_query_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>
          <!-- CD2 API 地址与 Token：常驻可编辑，不依赖 cd2_query_enabled（自检挂载核对也用它） -->
          <div class="setting-row setting-row-stacked row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">CD2 API 地址与 Token</div>
              <div class="text-caption text-medium-emphasis">供队列核对与健康自检核对挂载目录使用；地址填 MoviePilot 容器能访问到的 CD2 地址（不要填 127.0.0.1）</div>
            </div>
            <v-row density="compact" class="mt-2">
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">CD2 API 地址</div>
                <v-text-field v-model="config.cd2_api_url" placeholder="http://192.168.1.8:19798" variant="outlined" density="compact" hide-details></v-text-field>
              </v-col>
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">API Token</div>
                <v-text-field
                  v-model="config.cd2_api_token"
                  :placeholder="config.cd2_api_token_set ? '已配置（留空表示保持不变）' : '粘贴 CD2 生成的 Token'"
                  type="password"
                  variant="outlined"
                  density="compact"
                  hide-details
                  autocomplete="new-password"
                ></v-text-field>
              </v-col>
            </v-row>
            <div v-if="config.cd2_api_token_set && !config.cd2_api_token" class="text-caption text-success mt-1">
              已保存 Token（出于安全不回显）。留空保存＝保持不变；如需清除请填入一个空格再删掉后保存。
            </div>
          </div>
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">当前状态</div>
              <div class="text-caption text-medium-emphasis">疑似异常清单已并入看板的「异常清单」标签页内</div>
            </div>
            <v-chip size="small" variant="tonal" color="warning">
              {{ config.sync_pairs.filter((p) => (p.strm_dir || '').trim()).length }} / {{ config.sync_pairs.length }} 个映射已配置
            </v-chip>
          </div>
          <div class="setting-row setting-row-stacked row-pad-x py-3">
            <div>
              <div class="font-weight-bold text-body-2">未解决疑似异常催办提醒</div>
              <div class="text-caption text-medium-emphasis">定期重发未解决疑似异常提醒，间隔小时填 0 则仅首次提醒一次</div>
            </div>
            <v-row density="compact" class="mt-2">
              <v-col cols="12" sm="4">
                <div class="stacked-label text-caption text-medium-emphasis">提醒间隔（小时）</div>
                <v-text-field v-model.number="config.strm_suspect_remind_hours" type="number" step="1" min="0" variant="outlined" density="compact" hide-details></v-text-field>
              </v-col>
              <v-col cols="12" sm="4">
                <div class="stacked-label text-caption text-medium-emphasis">起始时段（点）</div>
                <v-text-field v-model.number="config.strm_suspect_remind_start_hour" type="number" step="1" min="0" max="23" variant="outlined" density="compact" hide-details></v-text-field>
              </v-col>
              <v-col cols="12" sm="4">
                <div class="stacked-label text-caption text-medium-emphasis">结束时段（点）</div>
                <v-text-field v-model.number="config.strm_suspect_remind_end_hour" type="number" step="1" min="0" max="23" variant="outlined" density="compact" hide-details></v-text-field>
              </v-col>
            </v-row>
          </div>
        </div>

        <!-- 组 6：刮削伴生文件复制 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center justify-space-between mb-2 row-pad-x py-2 settings-group-card radius-lg cursor-pointer" @click="toggleGroup('sidecar')">
          <span>刮削伴生文件复制</span>
          <v-icon size="18">{{ openGroups.sidecar ? 'mdi-chevron-up' : 'mdi-chevron-down' }}</v-icon>
        </div>
        <div v-show="openGroups.sidecar" class="settings-group-card settings-group-card--sidecar radius-lg overflow-hidden mb-4">
          <v-row density="compact" class="pa-3">
            <v-col cols="12">
              <div class="stacked-label text-caption text-medium-emphasis">刮削文件扩展名（逗号分隔，对所有开启「复制刮削伴生文件到 strm 目录」的映射全局生效）</div>
              <v-text-field
                v-model="config.sidecar_copy_extensions"
                variant="outlined"
                density="compact"
                placeholder="jpg,png,nfo,srt,ass,ssa"
                hint="默认 jpg,png,nfo,srt,ass,ssa；只增改不删除，strm 不被覆盖"></v-text-field>
            </v-col>
          </v-row>
          <div class="row-pad-x pb-3">
            <CollapsibleNote title="伴生文件复制的工作方式" class="mb-0">
              开启下方「复制刮削伴生文件到 strm 目录」时，它也是伴生文件的复制目标目录（即对应映射的「strm 目录」）。
              开启「确认成功后删除源文件」时，它也是伴生文件复制目标目录，注意清理可能先于下一轮复制执行；首次从当天 0 点开始，只增改不删除，失败会在下一轮重试。
            </CollapsibleNote>
          </div>
        </div>
      </v-card-text>

      <!-- 底部操作按钮 -->
      <v-card-actions class="config-actions card-pad-x py-3 border-t bg-surface">
        <v-btn variant="tonal" radius-sm color="primary" @click="notifySwitch">
          <v-icon start size="16">mdi-view-dashboard-outline</v-icon>
          查看监控看板
        </v-btn>
        <v-spacer></v-spacer>
        <v-btn variant="flat" color="primary" radius-sm class="px-6" @click="saveConfig" :loading="saving || preflighting" :disabled="saving || preflighting || healthLoading">保存配置</v-btn>
      </v-card-actions>
    </v-card>

    <!-- 保存预检弹窗：遇到严重问题时让用户选择（仍然保存走原快照，不递归预检） -->
    <v-dialog :model-value="preflightDialog" persistent max-width="640" scrollable @update:model-value="onPreflightDialogChange">
      <v-card class="radius-lg">
        <v-card-title class="text-subtitle-1 font-weight-bold">健康自检发现严重问题</v-card-title>
        <v-card-text>
          <div class="text-body-2 mb-2">以下问题可能影响上传或导致配置未按预期工作，请确认是否继续保存：</div>
          <div class="d-flex flex-column ga-2">
            <div v-for="it in preflightItems" :key="'pf-' + it.id" class="radius-sm pa-2 preflight-item-row">
              <div class="d-flex align-start justify-space-between ga-2">
                <div style="min-width: 0;">
                  <div class="text-body-2 font-weight-medium">
                    <span v-if="it.level === 'severe'" class="text-error">[严重]</span>
                    <span v-else class="text-warning">[注意]</span>
                    {{ it.title }}
                  </div>
                  <div class="text-caption text-medium-emphasis">{{ it.detail }}</div>
                </div>
                <v-btn size="x-small" variant="text" color="primary" @click="returnToPreflightTarget(it)">定位</v-btn>
              </div>
              <div v-if="it.fix" class="mt-1">
                <v-checkbox
                  :model-value="selectedFixIds.has(it.id)"
                  density="compact"
                  hide-details
                  color="primary"
                  :label="'改为建议值：' + String(it.fix.value)"
                  @update:model-value="toggleFixSelection(it.id, $event)"
                ></v-checkbox>
              </div>
            </div>
          </div>
        </v-card-text>
        <v-card-actions class="flex-wrap ga-2">
          <v-btn variant="text" radius-sm @click="returnToEdit">返回修改</v-btn>
          <v-spacer></v-spacer>
          <v-btn variant="tonal" color="warning" radius-sm :loading="saving" @click="saveAnyway">仍然保存</v-btn>
          <v-btn variant="flat" color="primary" radius-sm :disabled="selectedFixIds.size === 0" :loading="saving" @click="applyFixesAndSave">应用选中建议并保存</v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>
  </div>
</template>

<script setup>
import CollapsibleNote from './CollapsibleNote.vue'
import { overallChipColor, overallChipLabel, formatCheckedTime } from '../healthDisplay.js'
import { ref, computed, nextTick, onMounted } from 'vue'

const props = defineProps({
  model: { type: Object, default: () => ({}) },
  api: { type: Object, required: true },
})

const emit = defineEmits(['close', 'switch'])

const saving = ref(false)
const successMessage = ref(null)
const error = ref(null)

// 六组详细设置：默认全部收起，用 v-show 控制（保留 DOM 便于 Ctrl+F 搜索）
const groupDefs = [
  { key: 'ingest', label: '入库通道与调度' },
  { key: 'rate', label: '限流与风控' },
  { key: 'retry', label: '失败重试与超时' },
  { key: 'filter', label: '文件过滤与排除' },
  { key: 'strm', label: 'strm 交叉验证与催办' },
  { key: 'sidecar', label: '刮削伴生文件复制' },
]
const openGroups = ref({
  ingest: false,
  rate: false,
  retry: false,
  filter: false,
  strm: false,
  sidecar: false,
})

function toggleGroup(key) {
  openGroups.value[key] = !openGroups.value[key]
}

// 映射「更多映射设置」展开状态：按浏览器侧临时键 __uid 存，不写回后端
const pairExpanded = ref({})
let __uidCounter = 1

const config = ref({
  enabled: false,
  listen_transfer: true,
  source_scan_enabled: true,
  source_scan_cron: '*/30 * * * *',
  notify: true,
  delay_hours: 4.0,
  cron: '0 */2 * * *',
  sync_pairs: [],
  // 与后端 constants.DEFAULT_MEDIA_EXTENSIONS 逐字一致
  media_extensions: 'mp4,mkv,ts,iso,rmvb,avi,mov,mpeg,mpg,wmv,3gp,asf,m4v,flv,m2ts,tp,f4v,srt,ssa,ass,sup,sub,idx,vtt,mp3,flac,m4a,aac,opus,wav,mka,ape,wma',
  exclude_patterns: '@eaDir/\n#recycle/\n@__thumb/\n.DS_Store\n..*',
  sidecar_copy_extensions: 'jpg,png,nfo,srt,ass,ssa',
  rsync_timeout: 600,
  task_timeout: 3600,
  rate_limit_enabled: true,
  upload_batch_size: 200,
  upload_max_per_window: 500,
  upload_window_secs: 1800,
  backoff_secs: 3600,
  rate_limit_keywords: 'too many requests\nrate limit\n429\ntoo frequent\n频繁\n操作过快\n请稍后',
  force_cooldown_days: 7,
  auto_retry_enabled: false,
  auto_retry_limit: 3,
  strm_check_enabled: true,
  strm_generator: 'p115',
  strm_grace_minutes: 5,
  strm_suspect_remind_hours: 2,
  strm_suspect_remind_start_hour: 9,
  strm_suspect_remind_end_hour: 21,
  cd2_query_enabled: false,
  cd2_api_url: '',
  cd2_api_token: '',
  cd2_api_token_set: false,
})

const activePairIndex = ref(0)

// 场景预设：只映射 cleanup_source 与 copy_sidecars，不落库存储字段
const SCENE_PRESETS = {
  keep: { cleanup_source: false, copy_sidecars: false },
  sidecar: { cleanup_source: false, copy_sidecars: true },
  staging: { cleanup_source: true, copy_sidecars: false },
}
const sceneItems = [
  { title: '普通库（保留本地）', value: 'keep' },
  { title: '普通库 + 刮削同步', value: 'sidecar' },
  { title: '中转库（确认后清理本地）', value: 'staging' },
  { title: '自定义', value: 'custom', props: { disabled: true } },
]

function presetOf(pair) {
  const cleanup = Boolean(pair && pair.cleanup_source)
  const sidecar = Boolean(pair && pair.copy_sidecars)
  for (const [k, v] of Object.entries(SCENE_PRESETS)) {
    if (v.cleanup_source === cleanup && v.copy_sidecars === sidecar) return k
  }
  return 'custom'
}

// 按当前开关组合推断所属场景（staging/sidecar/keep/custom），供标签与加载展开用
function pairSceneOf(pair) {
  return presetOf(pair)
}

function applyPreset(pair, key) {
  const vals = SCENE_PRESETS[key]
  if (!vals || !pair) return // 自定义项或被禁用项直接忽略，绝不改写
  pair.cleanup_source = vals.cleanup_source
  pair.copy_sidecars = vals.copy_sidecars
  if (key === 'staging' || key === 'sidecar') {
    if (pair.__uid) pairExpanded.value[pair.__uid] = true
  }
}

function presetComboText(pair) {
  const preset = presetOf(pair)
  if (preset === 'keep') return '普通库（保留本地）：不删源文件，也不自动复制刮削文件到 strm 目录。'
  if (preset === 'sidecar') return '普通库 + 刮削同步：保留源文件，把刮削图片/nfo/字幕复制到 strm 目录。'
  if (preset === 'staging') return '中转库（确认后清理本地）：确认 .strm 生成后自动删除源文件释放空间。'
  return '自定义：当前开关组合不属于标准预设（可在更多映射设置中调整）。'
}

function isPairExpanded(pair) {
  return Boolean(pair && pair.__uid && pairExpanded.value[pair.__uid])
}

function togglePairExpanded(pair) {
  if (!pair || !pair.__uid) return
  pairExpanded.value[pair.__uid] = !pairExpanded.value[pair.__uid]
}

// ---- 健康自检前端状态与逻辑 ----
const healthLoading = ref(false)
const healthItems = ref([])
const healthSummary = ref(null)
const selectedFixIds = ref(new Set())
const preflighting = ref(false)
const preflightDialog = ref(false)
const preflightItems = ref([])
const preflightSnapshot = ref(null)

const visibleHealthItems = computed(() => {
  // 有异常或建议时优先展示非 ok 项；全 ok 时展示前几条正常项供确认
  const nonOk = healthItems.value.filter((it) => it.level !== 'ok')
  return nonOk.length ? nonOk : healthItems.value.slice(0, 5)
})

const fixableCount = computed(() => healthItems.value.filter((it) => Boolean(it.fix)).length)

function healthLevelLabel(level) {
  return { ok: '正常', notice: '注意', severe: '严重', unverified: '未核实' }[level] || level
}

function healthLevelTextClass(level) {
  return { ok: 'text-success', notice: 'text-warning', severe: 'text-error', unverified: 'text-info' }[level] || ''
}

function toggleFixSelection(id, checked) {
  const next = new Set(selectedFixIds.value)
  if (checked) next.add(id)
  else next.delete(id)
  selectedFixIds.value = next
}

function applyCheckedSuggestions(items) {
  // 只应用选中项的数值建议（fix.scope === 'global'），绝不整批覆盖表单
  for (const it of items || []) {
    if (it && it.fix && it.fix.scope === 'global' && selectedFixIds.value.has(it.id)) {
      config.value[it.fix.key] = it.fix.value
    }
  }
  selectedFixIds.value = new Set()
}

async function runHealthCheck(persist = false) {
  if (healthLoading.value || preflighting.value) return
  healthLoading.value = true
  error.value = null
  try {
    const res = await props.api.post('plugin/Rsync115Sync/health_check', {
      config: _payloadForBackend(),
      persist: Boolean(persist),
    })
    if (res && res.success) {
      healthItems.value = Array.isArray(res.items) ? res.items : []
      healthSummary.value = res.summary || null
      selectedFixIds.value = new Set()
    } else {
      error.value = (res && res.message) || '健康自检暂不可用，请稍后再试'
    }
  } catch (e) {
    error.value = '健康自检请求失败：' + (e?.message || e)
  } finally {
    healthLoading.value = false
  }
}

async function loadHealthSummary() {
  try {
    const res = await props.api.get('plugin/Rsync115Sync/health_summary')
    if (res && res.success && res.summary) {
      healthSummary.value = res.summary
    }
  } catch (_e) {
    // 读取失败不影响配置页使用
  }
}

function _scrollTargetIntoView(selector) {
  nextTick(() => {
    const root = document.querySelector('.config-body')
    const el = root && root.querySelector(selector)
    if (!root || !el) return
    // v-show 切为可见后重新计算位置，直接调浏览器原生滚动（在弹窗内平滑滚到该控件）
    el.scrollIntoView({ block: 'center', behavior: 'auto' })
    const input = el.querySelector('input')
    if (input) input.focus()
  })
}

function focusConfigTarget(it) {
  if (!it) return
  if (it.group && groupDefs.some((g) => g.key === it.group)) {
    openGroups.value[it.group] = true
  }
  const idx = (it.pair_index !== null && it.pair_index !== undefined) ? it.pair_index : null
  if (idx !== null && config.value.sync_pairs[idx]) {
    const pair = config.value.sync_pairs[idx]
    activePairIndex.value = idx
    if (pair.__uid) pairExpanded.value[pair.__uid] = true
    // 只在当前激活的映射卡片（v-window-item 里其余隐藏）内查找，避免滚到隐藏卡片
    _scrollTargetIntoView(
      `.v-window-item .pair-card .pair-more-settings input, .v-window-item .pair-card input`
    )
    return
  }
  // 分组内容卡带自己的修饰类（settings-group-card--<group>），
  // 直接定位到被打开的那一组，而不是整页第一张 settings-group-card
  const groupKey = it.group || ''
  const groupSelector = groupKey
    ? `.settings-group-card--${groupKey} input`
    : '.config-body .settings-group-card input'
  _scrollTargetIntoView(groupSelector)
}

function returnToPreflightTarget(it) {
  preflightDialog.value = false
  preflighting.value = false
  focusConfigTarget(it)
}

function returnToEdit() {
  // 返回修改：丢弃弹窗内勾选的数值建议，不保存也不应用勾选
  selectedFixIds.value = new Set()
  preflightDialog.value = false
  preflighting.value = false
  const firstSevere = preflightItems.value.find((it) => it.level === 'severe') || preflightItems.value[0]
  if (firstSevere) focusConfigTarget(firstSevere)
}

function onPreflightDialogChange(open) {
  if (!open) returnToEdit()
}

async function _persistSavedHealthSummary() {
  // 保存成功后刷新自检摘要：与后端单飞锁互斥，避免与手动自检并发时互相覆盖
  healthLoading.value = true
  try {
    const res = await props.api.post('plugin/Rsync115Sync/health_check', {
      config: _payloadForBackend(),
      persist: true,
    })
    if (res && res.success && res.summary) {
      healthSummary.value = res.summary
      healthItems.value = Array.isArray(res.items) ? res.items : []
    }
  } catch (_e) {
    // 保存已成功，仅刷新自检摘要失败不影响结果
  } finally {
    healthLoading.value = false
  }
}

async function _commitSave(payload, noteSuffix = '', savedSummary = null) {
  saving.value = true
  error.value = null
  successMessage.value = null
  try {
    const res = await props.api.post('plugin/Rsync115Sync/config', payload)
    if (res && res.success) {
      successMessage.value = (res.message || '配置保存成功') + noteSuffix
      config.value.cd2_api_token = ''
      preflightDialog.value = false
      await loadConfig()
      // 预检已跑过同一份快照且无严重项时直接复用其摘要，避免重复探测
      if (savedSummary) {
        healthSummary.value = savedSummary.summary || null
        healthItems.value = Array.isArray(savedSummary.items) ? savedSummary.items : []
      } else {
        await _persistSavedHealthSummary()
      }
    } else {
      error.value = res?.message || '保存配置失败'
    }
  } catch (e) {
    error.value = e?.message || '保存配置失败'
  } finally {
    saving.value = false
    preflighting.value = false
  }
}

async function saveAnyway() {
  // 「仍然保存」提交预检开始时的快照，不应用弹窗里勾选的建议，也不重新预检
  const snapshot = preflightSnapshot.value || _payloadForBackend()
  // 严重项路径不预检复用：仍走保存后持久化刷新摘要
  await _commitSave(snapshot, '')
}

async function applyFixesAndSave() {
  // 只在用户勾选了建议项时可点；应用勾选项后保存，不循环进预检
  const chosen = preflightItems.value.filter((it) => it.fix && selectedFixIds.value.has(it.id))
  for (const it of chosen) {
    config.value[it.fix.key] = it.fix.value
  }
  selectedFixIds.value = new Set()
  preflightDialog.value = false
  await _commitSave(_payloadForBackend(), '')
}

async function saveConfig() {
  if (saving.value || preflighting.value || healthLoading.value) return
  preflighting.value = true
  error.value = null
  successMessage.value = null
  const snapshot = _payloadForBackend()
  let preItems = []
  let preSummary = null
  try {
    const res = await props.api.post('plugin/Rsync115Sync/health_check', {
      config: snapshot,
      persist: false,
    })
    if (!res || !res.success) {
      error.value = (res && res.message) || '健康自检暂不可用，请稍后重试（本次尚未保存）'
      preflighting.value = false
      return
    }
    preItems = Array.isArray(res.items) ? res.items : []
    // 预检结果可复用：保存成功后不再重复探测同一份配置
    preSummary = { summary: res.summary || null, items: preItems }
  } catch (e) {
    error.value = '健康自检暂不可用，请稍后重试（本次尚未保存）'
    preflighting.value = false
    return
  }

  const severe = preItems.filter((it) => it.level === 'severe')
  const noticeCount = preItems.filter((it) => it.level === 'notice').length
  const unverifiedCount = preItems.filter((it) => it.level === 'unverified').length

  if (severe.length > 0) {
    // 仅严重项触发保存前确认弹窗；注意项和未核实项直接放行保存
    preflightSnapshot.value = snapshot
    preflightItems.value = severe.concat(preItems.filter((it) => it.level !== 'severe'))
    selectedFixIds.value = new Set()
    preflightDialog.value = true
    return // preflighting 在弹窗选择分支或 _commitSave 中复位
  }

  // 无严重项直接保存；有注意/未核实项在保存成功提示后附一句纯文本说明
  let suffix = ''
  if (noticeCount > 0) suffix = `（另有 ${noticeCount} 项参数优化建议，可在健康自检查看）`
  else if (unverifiedCount > 0) suffix = `（有 ${unverifiedCount} 项环境检查未核实，可点立即自检查看原因）`
  await _commitSave(snapshot, suffix, preSummary)
}

// ---- 限流可读化 ----
const windowHumanText = computed(() => {
  const s = Number(config.value.upload_window_secs) || 0
  if (s <= 0) return '（未设置）'
  if (s % 3600 === 0) return `${s / 3600} 小时`
  if (s % 60 === 0) return `${s / 60} 分钟`
  return `${s} 秒`
})

const effectiveRateText = computed(() => {
  const n = Number(config.value.upload_max_per_window) || 0
  const s = Number(config.value.upload_window_secs) || 0
  if (n <= 0 || s <= 0) return '未启用'
  const perMin = (n * 60) / s
  if (perMin >= 10) return `${perMin.toFixed(0)} 个/分钟`
  if (perMin >= 1) return `${perMin.toFixed(1)} 个/分钟`
  return `${(perMin * 60).toFixed(0)} 个/小时`
})

const rateConfigWarnings = computed(() => {
  const warns = []
  const batch = Number(config.value.upload_batch_size) || 0
  const quota = Number(config.value.upload_max_per_window) || 0
  const win = Number(config.value.upload_window_secs) || 0
  const backoff = Number(config.value.backoff_secs) || 0
  if (quota <= 0) warns.push('单窗口配额为 0：限流将拦截全部上传，建议保持 500 或更高。')
  if (batch <= 0) warns.push('单批上限为 0：单次将不处理任何文件。')
  if (batch > 0 && quota > 0 && batch > quota) {
    warns.push(`单批上限（${batch}）大于窗口配额（${quota}）：建议把单批上限设为不高于窗口配额。`)
  }
  if (win <= 0) warns.push('窗口时长需大于 0 秒，否则配额会立即失效。')
  if (backoff > 0 && backoff < 60) warns.push(`退避时长仅 ${backoff} 秒：建议至少 300 秒。`)
  if (quota > 0 && win > 0) {
    const perMin = (quota * 60) / win
    if (perMin > 60) warns.push(`当前速率约 ${perMin.toFixed(0)} 个/分钟，触发 115 风控的风险较高。`)
  }
  return warns
})

// Tab 名称优先使用「任务备注名称」，留空时回退到序号占位
function pairTabLabel(pair, idx) {
  const name = String((pair && pair.name) || '').trim()
  return name || `映射任务 #${idx + 1}`
}

function addPair() {
  const uid = `puid-${__uidCounter++}`
  config.value.sync_pairs.push({
    __uid: uid,
    name: '',
    src: '',
    dest: '',
    strm_dir: '',
    pan_dir: '',
    all_ext: false,
    cleanup_source: false,
    delete_torrents: false,
    copy_sidecars: false,
  })
  // 新增后自动切到新映射（Tab 与内容同步）
  activePairIndex.value = config.value.sync_pairs.length - 1
}

// 前端只做字符串前缀近似判断（不解析符号链接），最终以运行时日志为准
function _normDirForCompare(value) {
  const s = String(value || '').trim().replace(/\/+$/, '')
  return s.replace(/\/+/g, '/')
}

function _dirsOverlap(a, b) {
  const ra = _normDirForCompare(a)
  const rb = _normDirForCompare(b)
  if (!ra || !rb) return false
  return ra === rb || ra.startsWith(rb + '/') || rb.startsWith(ra + '/')
}

function sidecarPathOverlapReason(pair) {
  if (!pair || !pair.copy_sidecars) return ''
  const src = (pair.src || '').trim()
  const strm = (pair.strm_dir || '').trim()
  if (strm && _dirsOverlap(src, strm)) return '源目录与 strm 目录重叠'
  for (const other of config.value.sync_pairs || []) {
    if (other === pair) continue
    if (strm && (other.src || '').trim() && _dirsOverlap(strm, other.src)) {
      return 'strm 目录与其它映射的源目录重叠'
    }
    if (strm && other.copy_sidecars && (other.strm_dir || '').trim() && _dirsOverlap(strm, other.strm_dir)) {
      return 'strm 目录与其它映射的 strm 目录重叠'
    }
  }
  return ''
}

function removePair(index) {
  config.value.sync_pairs.splice(index, 1)
  // 删除当前映射后落到相邻项：删中间/第一个时 idx 自然指向下一项，
  // 删最后一个则回退到前一个；全部删空回到第 0 项（空态提示接管）。
  if (config.value.sync_pairs.length) {
    activePairIndex.value = Math.min(index, config.value.sync_pairs.length - 1)
  } else {
    activePairIndex.value = 0
  }
}

function notifyClose() {
  if (_isDirty() && !window.confirm(
    '有未保存的修改，确定要关闭吗？\n\n关闭后这些改动会丢失。'
  )) {
    return
  }
  emit('close')
}

function notifySwitch() {
  emit('switch')
}

async function loadConfig() {
  try {
    const res = await props.api.get('plugin/Rsync115Sync/config')
    if (res && res.success && res.data) {
      // 保存成功后重载：按位置保留浏览器临时 __uid（用于映射折叠状态），不写回后端
      const prevUids = (config.value.sync_pairs || []).map((p) => p && p.__uid)
      Object.assign(config.value, res.data)
      const uids = (config.value.sync_pairs || []).map((p, i) => (p && p.__uid) || prevUids[i] || `puid-${__uidCounter++}`)
      config.value.sync_pairs.forEach((p, i) => {
        p.__uid = uids[i]
        // R9: 已保存为「中转库/刮削同步」的映射，加载后自动展开更多设置，
        // 直接露出 strm 目录；用户手动收起后不再强制展开。
        if (pairSceneOf(p) === 'staging' || pairSceneOf(p) === 'sidecar') {
          pairExpanded.value[p.__uid] = true
        }
      })
      _snapshot = _serializeForDirty()
    }
  } catch (e) {
    console.error('读取配置失败:', e)
  }
}

let _snapshot = ''

function _serializeForDirty() {
  try {
    const payload = _payloadForBackend()
    delete payload.cd2_api_token_set
    delete payload.cd2_last_error
    delete payload.cd2_api_token
    return JSON.stringify(payload)
  } catch (_e) {
    return _snapshot
  }
}

function _isDirty() {
  return _snapshot !== '' && _serializeForDirty() !== _snapshot
}

function _payloadForBackend() {
  const payload = JSON.parse(JSON.stringify(config.value))
  for (const p of payload.sync_pairs || []) {
    delete p.__uid
  }
  // Token 三态：已配置且输入框为空 → 删键保持不变；从未配置且为空 → 发空串
  if (!payload.cd2_api_token) {
    if (payload.cd2_api_token_set) {
      delete payload.cd2_api_token
    } else {
      payload.cd2_api_token = ''
    }
  }
  delete payload.cd2_api_token_set
  delete payload.cd2_last_error
  return payload
}

onMounted(() => {
  try { localStorage.removeItem('rsync115sync.showAdvanced') } catch (_e) {}
  loadConfig()
  loadHealthSummary()
})
</script>

<style scoped>
/* ---- 圆角：本组件自己定义，不用框架的 rounded-* ----
   ⚠️ 为什么不覆盖 `.rounded-xl` / `.rounded-lg`：它们是 Vuetify 的全局实用类
   **且带 `!important`**（xs2px / sm4px / md6px / lg8px / xl24px / 0）。
   联邦插件与宿主共用同一个文档，覆盖它们会波及其它插件的界面，而且属于
   "用 !important 改别人的东西"。改用本组件自己的类名表达自己的意图：
     用户要求「圆角弧度减少一半」→ 24px 的卡片类收成 12px、8px 的按钮/块类收成 4px。 */
.radius-lg {
  border-radius: 12px !important;
}
/* 框外标题：**无条件显示**。
   ⚠️ 这一段前后改过四轮，记录清楚它现在为什么是这个样子：

   **原方案（已废弃）**：给 v-text-field 传 `label=`，再用 CSS 把它藏掉 ——
   先 hide 框内那份、再把边框缺口（notch）压成 0。理由是"保留 label 供桌面端用"。
   结果：CSS 与产物逐字验证都对，但用户实测**始终看不到上下排列**。
   根因是 Vuetify 在 outlined 变体里把 label 渲染成**两份**
   （`v-field__field` 里一份、`v-field__outline__notch` 里一份），缺口宽度由
   notch 里那份决定；只要宿主的样式加载顺序与我的假设有半点不同，就会出现
   豁口或残留。而"藏掉别人的 DOM"这条路，本来就要依赖对别人内部结构的准确假设。

   **现方案**：**不传 `label`**。Vuetify 的源码里 notch 与框内 label 都由
   `hasLabel = !!(props.label || slots.label)` 控制 —— 不给 label，它们
   **根本不会被渲染**。于是不需要 hide、不需要压缺口、不存在加载顺序问题。

   这条经验的普适形式：**当一个效果需要"渲染出来再藏掉"时，先找找能不能
   让它压根不渲染。** 依赖"别人内部结构 + 我的样式覆盖"是脆的；
   依赖"我不产生那个结构"是稳的。 */
.stacked-label {
  display: block;
  margin-bottom: 4px;
}
.radius-sm {
  border-radius: 4px !important;
}

/* ---- 横向留白：本组件自己控制，不动框架的 .px-4 / .px-5 ----
   ⚠️ 为什么不直接覆盖 `.px-5`：那是 Vuetify 的**全局实用类**（$spacer 4px × 5
   = 20px），联邦插件与宿主共用同一个文档 —— 在这里覆盖它会波及其它插件的界面，
   而且属于"用 !important 改别人的东西"，出问题极难定位。
   正确做法是**用自己的类**表达自己的意图（本插件的留白是 12px / 10px），
   模板里不再使用会把 20px 带进来的通用类。
   手机屏幕窄，这 8~10px 的收窄是实打实还给内容的。 */
.card-pad-x {
  padding-left: 12px !important;
  padding-right: 12px !important;
}
.row-pad-x {
  padding-left: 10px !important;
  padding-right: 10px !important;
}

.plugin-config {
  width: 100%;
  /* 高度链的**起点**：模板上的 `h-100`（= height:100%!important）让它填满
     宿主 .v-card-text。这里的 `border-box` 是承重的 —— 不加它，18px 的上下
     留白会叠在 100% 高度**之外**，卡片比可用高度多出 36px，
     于是底部保存按钮被推出容器、卡片的 overflow-hidden 把它裁掉。 */
  box-sizing: border-box;
  /* 桌面端外边距。原为内联 style 且带 !important，
     导致媒体查询无法覆盖；现收敛到此处作为唯一来源，便于移动端收窄 */
  padding: 18px 22px !important;
}
.config-main-card {
  background: rgb(var(--v-theme-surface));
  width: 100%;
  /* 高度保底（第二道防线），与看板 .page-main-card 同值同理由：
     宿主容器高度异常、或百分比链因别的改动断掉时，卡片也不会塌成 0。
     ⚠️ 刻意用**绝对值**而不是 vh：宿主弹窗在移动端是 fullscreen（高度=视口），
     用视口单位会让卡片比容器更高，等于用一个裁切换另一个裁切。 */
  min-height: 240px;
}
.header-surface {
  background: linear-gradient(135deg, rgba(var(--v-theme-primary), 0.08) 0%, rgba(var(--v-theme-primary), 0.02) 100%);
  border-bottom: 1px solid rgba(var(--v-theme-on-surface), 0.08);
}
/* 顶栏标题与副标题：仅调整外边距，不覆盖 text-caption 的小字号行高，
   保证 12px 中文文本的可读性 */
.header-card-item .header-subtitle {
  margin-top: 6px;
}
/* 标题栏里的「高级设置」开关：Vuetify 的 v-switch 默认带上下 padding，
   放进一行高的标题栏会把整栏撑高。这里只压掉外边距，不动尺寸 ——
   开关本身的触控目标要保持可点。 */
.adv-switch {
  flex: 0 0 auto;
  margin: 0;
}
.adv-switch :deep(.v-input__control),
.adv-switch :deep(.v-selection-control) {
  min-height: 0;
}
.adv-switch :deep(.v-label) {
  /* 开关右侧的文字标签不用（文字在 .adv-label 里），留空避免撑宽 */
  display: none;
}
/* PopUp 内 Title 与下方 Content 的间距必须用 margin 实现：
   宿主默认给 .v-card-item + .v-card-text 设置了 padding-block-start: 0 !important，
   内容区顶部内边距被强制归零，与看板同源，间距由 margin-top 提供。
   此处不能依赖相邻选择器：保存成功/失败提示条会插在两者之间，
   故直接按内容区类名设置，保证提示条出现时间距依然稳定。 */
.config-body {
  margin-top: 16px;
  /* ⚠️ 弹性子项默认 `min-height: auto`，会拒绝收缩到内容高度以下 ——
     高度链正常时它也无害，但一旦内容变多，它会让本区**撑高整张卡片**
     而不是自己滚动，标题栏与底栏随之被挤出可见区。
     显式 `min-height: 0` 是 flex + overflow 组合的标准做法（与看板同源）。 */
  min-height: 0;
}
/* ===== 固定顶栏与底栏（桌面端与移动端同一套） =====
   用户要求：「配置页面，顶部 title 包含高级设置的按钮部分固定」。
   底栏的「保存配置」同理 —— 表单有几十个字段，滚到下面想保存时按钮在手边。

   ## 为什么不是 flex 高度链

   第一版按看板 `Page.vue` 的写法做：根 div 加 `h-100`，让卡片自己成为滚动容器，
   标题栏与底栏由 `flex: none` 自然固定。**在真实宿主里这条链不成立**：

   宿主（`PluginConfigDialog.vue`）的结构是
     `<VDialog scrollable>` → `.v-overlay__content` → `.v-card` →
        `.v-card-text.pa-0` → 本组件根 div
   实测（Chromium + 真实 Vuetify 样式表 + 我们构建出的 CSS，1280×900）：
     · `#oc`        h=852  height=852px  display=flex   ← 确定高度
     · 宿主 .v-card  h=852  height=852px  display=flex
     · .v-card-text  h=852  height=852px  display=block  ← **百分比基准到这里就没了**
     · 本组件根 div  h=2512 height=2512px                ← `h-100` 解析成 auto
   `.v-card-text` 自身高度是 flex 决定的，CSS 里它没有可被百分比引用的
   `height`，于是所有后代元素的 `height:100%` 都退化成 `auto`。
   结果 `overflow-y: auto` 永不触发，**滚动实际发生在宿主 `.v-card-text` 上**
   （实测 `hostScrolls: true`、`body: false`），标题栏与底栏一起被滚走。
   移动端走 `fullscreen` 分支时更直接：滚动容器是 `.v-overlay__content`。

   两端都是「祖先在滚、插件够不着」，所以 `h-100` 那条路在这里是死路，
   根 div 上的 `h-100` 仅作为语义标记保留（无害）。

   ## 实际做法：sticky，并放开**本卡片**的 overflow

   `position: sticky` 是唯一能相对**祖先滚动容器**定位的机制。它要求从 sticky
   元素到滚动容器之间没有 `overflow != visible` 的祖先，否则会被那个祖先截住。

   实测（真实 Vuetify 样式表 + 1280×900，逐项放开 overflow 对比）：

     | 放开哪一层        | 标题栏 | 保存条 |
     | 都不放开          | ✗ top=-1636 | ✓ |
     | 只放开本卡片 ✓     | ✓ top=24    | ✓ bottom=876 |
     | 只放开宿主 .v-card | ✓          | ✗ bottom=2536 |
     | 只放开宿主 .v-card-text | ✓     | ✗ bottom=2536 |

   **只放开本卡片就够了**，而且必须只放开它：放开宿主那两层会让
   `.v-overlay__content` 不再裁剪，底栏随之失效。所以只需 `.config-main-card`
   一条规则 —— 本组件自己的类，不 `:deep()` 碰宿主的任何元素。

   放开 `overflow:hidden` 的代价可以忽略：宿主给本弹窗 `.v-card` 的圆角是 4px
   （移动端 fullscreen 更是强制 `border-radius: 0`），少了裁剪只是四角不再是
   弧形；而"标题栏滚没、保存按钮找不到"是实打实的功能损失。

   ## 实测结果（同一份构建产物，Chromium 158）

     |           | 桌面 1280×900      | 移动 390×844       |
     | 标题栏    | top=24（固定在视口）| top=0             |
     | 保存条    | bottom=876 / 900   | bottom=844 / 844  |

   修复前两端分别是 top=-1672 / top=-1704，即已完全滚出视口。

   ⚠️ 这段规则**故意不带媒体查询**：桌面端同样需要它。曾经误以为桌面端由
   flex 链解决、只有移动端要 sticky —— 那是测试 harness 少了 `.v-dialog`
   类造成的假象，真实结构里两端都断在同一个位置。 */
.config-main-card {
  overflow: visible !important;
}
.header-surface {
  position: sticky;
  top: 0;
  z-index: 3;
  /* sticky 元素必须自身不透明，否则表单内容从下面透出来。
     header-surface 本身是半透明渐变，这里补一层实色底。 */
  background-color: rgb(var(--v-theme-surface));
}
.config-actions {
  position: sticky;
  bottom: 0;
  z-index: 3;
}
/* 保存反馈浮层：固定在视口顶部，任何滚动位置都能立刻看到。
   Teleport 到 body 后不受宿主弹窗 transform / overflow 的影响；
   z-index 需高于 Vuetify 弹窗（约 2400）才能盖在配置弹窗之上。
   pointer-events 只放开提示条本身，避免透明外框挡住下方表单点击。 */
.config-toast {
  position: fixed;
  top: 16px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 10000;
  width: min(560px, calc(100vw - 24px));
  max-height: calc(100vh - 32px);
  overflow-y: auto;
  pointer-events: none;
}
.config-toast :deep(.v-alert) {
  pointer-events: auto;
}

.header-icon-box {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(var(--v-theme-primary), 0.12);
}
.settings-group-card {
  background: rgb(var(--v-theme-surface));
  border: 1px solid rgba(var(--v-theme-on-surface), 0.08);
}
.pair-card {
  background: rgba(var(--v-theme-on-surface), 0.02);
  border: 1px solid rgba(var(--v-theme-on-surface), 0.07);
}
/* 映射 Tab 名称过长时省略，避免撑爆 Tab 条 */
.pair-tab-label {
  display: inline-block;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}
.empty-hint-box {
  border: 1px dashed rgba(var(--v-theme-on-surface), 0.16);
}

/* 设置行的宽度分配：说明文字可收缩换行，右侧控件**不被挤压**。
   背景：设置行是 `justify-space-between` 的横排（左说明 + 右控件）。flex 子项
   默认 `min-width: auto`，即「不得窄于内容的最小可排布宽度」—— 长说明段落
   （如「源端补齐扫描」那四行）在窗口不够宽时拒绝收缩，于是把右侧的开关
   压成一条细缝甚至顶出卡片。给它 min-width:0 才允许折行，再让控件
   flex-shrink:0 保持自身尺寸，两者合起来才是「文字让位、控件不动」。
   Long description blocks cannot shrink by default (min-width:auto), so they
   squeeze the trailing control out of the card; allow the text to wrap instead. */
/* 设置行：文字列可收缩，控件不被压缩。
   ⚠️ `min-width: 0` 只解决"**允许**收缩"。line-breaking 仍可能不够 ——
   长英文、代码片段、cron 表达式这类"不可断词"会把文字列的 min-content 撑得很宽，
   于是控件被挤到只剩一条缝或整个溢出可视区（用户实测两次：「源端补齐扫描」
   挤压开关、「源端扫描 Cron」输入框看不见）。

   `flex-wrap: wrap` 是这里的关键：一行放不下时**整块换到下一行**，
   控件永远拿满整行宽度 —— 而不是跟文字列在同一行里互相挤压。
   这样"会不会被挤掉"就不再取决于文字多长、用户窗口多宽。 */
.setting-row {
  flex-wrap: wrap;
  gap: 8px;
  /* ⚠️ 纵容横向溢出会把控件"推到看不见的地方"。
     卡片是 overflow-hidden，而设置行是横排 —— 只要有一样东西把内容撑宽，
     右侧那一列（含输入框）就被裁掉，且**没有任何滚动条可救**。
     设置行的职责是"排布"，不该有横向溢出；内容太宽就靠换行解决（见下）。 */
  overflow: hidden;
}
/* 说明文字块：允许在**任意字符**处断行。
   默认的 `overflow-wrap` 只在"整词放不下"时断，而 cron 表达式、URL、路径这类
   不含空格的串在浏览器眼里是"一个超长的词"，放不下就直接溢出。
   `word-break: break-word` 对中文无影响（中文本来就可断），对超长英文串有效。 */
/* 给需要显式换行的长串（URL 等）用 */
.wrap-anywhere {
  word-break: break-all;
  overflow-wrap: anywhere;
}
/* ⚠️ 文字列的 `flex-basis` 决定**何时换行**，这里的取值是承重的。
   若写成 `flex: 1 1 auto; min-width: 0`（本文件的早期写法），文字列可以一路
   收缩到 0 —— 于是容器再窄也**永远不会触发换行**，控件就一直被挤在剩余的那点
   宽度里。`min-width: 0` 解决的是"文字能在列内折行"，不是"列本身该多窄"。
   给定一个基准宽度后：装得下就并排（文字占据剩余空间），装不下就整体换行。 */
.setting-row > div:first-child {
  flex: 1 1 20rem;
  min-width: 15rem;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.setting-row > .v-switch,
.setting-row > .v-text-field,
.setting-row > .v-chip,
.setting-row > .v-btn {
  flex: 0 0 auto;
}
/* 开关/状态行（.setting-row-inline）：左侧文字多则换行，右侧控件始终保持在同一行右侧 */
.setting-row-inline {
  flex-wrap: nowrap !important;
}
.setting-row-inline > div:first-child {
  flex: 1 1 auto;
  min-width: 0;
  margin-right: 12px;
}
.setting-row-inline > .v-switch,
.setting-row-inline > .v-chip,
.setting-row-inline > .v-btn {
  flex: 0 0 auto;
}
/* 控件本身也不得溢出容器 */
.setting-row > .v-text-field {
  max-width: 100%;
}
/* 「标签在上、输入框在下」的纵向设置行。
   为什么单独做一个类：横排本来就要依赖 flex 的收缩与换行计算，而那个计算
   在真实宿主里出过三次意外（开关被挤成缝、输入框消失 ×2）。
   含输入框的行干脆不参与这套计算 —— 纵排下"被旁边文字挤压"在结构上不存在。 */
.setting-row-stacked {
  display: block;
}
.setting-row-stacked > div:first-child {
  /* 覆盖横排时给文字列设的 flex 属性 —— 纵排下它们没有意义 */
  flex: none;
  min-width: 0;
}
.max-field {
  width: 100%;
  max-width: 240px;
}
/* ⚠️ 这里刻意**不**给控件加 `flex: 1 1 100%`。那会让每个输入框永远独占一行
   （即使宽屏有空间），把原本紧凑的"左说明 + 右输入框"布局改掉。
   已有的 `flex: 0 0 auto`（见上）配合父级 `flex-wrap: wrap` 已经足够：
   控件**不允许**收缩 → 一行放不下时只能换行 → 换行后它保持自己的宽度、完整可见。
   即"宽屏保持原样、窄屏自动换行"，不需要任何断点判断。 */

/* ===== 移动端适配 =====
   设置页每行都是「左说明 + 右控件（开关/按钮）」的 justify-space-between 横排，
   窄屏下右侧控件会被挤出卡片；底部操作条的两个按钮同理。
   断点沿用 Vuetify 的 sm（600px）。 */
@media (max-width: 599.98px) {
  /* 移动端收窄外层留白，把宽度还给表单内容 */
  .plugin-config {
    padding: 10px 12px !important;
  }

  /* ===== 移动端固定标题栏/底栏：与桌面端同一套规则，见文件末尾 =====
     桌面端那份规则写在不带媒体查询的位置（两端都要），移动端这里只做
     断点特有的补充。规则本身与理由集中写在 `/* ---- 固定顶栏与底栏 ---- *\/`
     那一段，避免同一机制在两处各写一份、日后改一处漏一处。 */

  /* 同看板：.v-card-item 的 append 列按 max-content 固定宽度、不会收缩，
     窄屏下关闭按钮会被顶出卡片并被 overflow-hidden 裁掉。
     改为 minmax(0, max-content)，允许在宽度不足时收缩。 */
  :deep(.v-card-item) {
    grid-template-columns: max-content minmax(0, auto) minmax(0, max-content);
  }
  :deep(.v-card-item__content) {
    min-width: 0;
  }
  /* 标题栏里的「高级设置」开关：窄屏下省掉文字标签，只留开关本体。
     标题栏宽度已经很紧（标题 + 徽标 + 开关 + 关闭按钮），
     文字标签在这里是第一个该让位的东西 —— 开关本身仍带 title 属性。 */
  .adv-label {
    display: none;
  }
  /* 映射 Tab 名称在窄屏更短一些，避免占满 Tab 条 */
  .pair-tab-label {
    max-width: 110px;
  }
  /* 手机端不显示左右箭头：直接左右滑动 Tab 条 / 卡片即可 */
  .mapping-tabs :deep(.v-slide-group__prev),
  .mapping-tabs :deep(.v-slide-group__next) {
    display: none;
  }
  /* 设置行：默认改为纵向排列，避免控件被挤出右边界 */
  .setting-row {
    flex-direction: column;
    align-items: flex-start !important;
    gap: 8px;
  }
  .setting-row > div:first-child {
    flex: 0 0 auto;
    min-width: 0;
  }
  .setting-row > .v-switch {
    margin-left: -8px; /* 抵消 Vuetify 开关自带的左侧内缩，与说明文字左缘对齐 */
  }

  /* ④ **开关行保持单行并排（文字过多自动换行，右侧开关钉在右侧）**
     用户反馈：「手机端样式也尽量让左侧文字，过多就换行，右侧开关，看起来是一行，目前前端样式看起来是两行了」
     原因：此前未设 flex-wrap: nowrap，且 div:first-child 在手机端继承了 flex: 0 0 auto，
     导致长说明文字撑满宽度后把开关挤到了下一行。
     现解法：
       1. 主轴为 row，强制 flex-wrap: nowrap 禁止开关掉下去；
       2. 左侧 div:first-child 设为 flex: 1 1 auto; min-width: 0; margin-right: 12px;，文字过多自动内部折行；
       3. 右侧开关/徽标 flex: 0 0 auto 不被压缩，对齐在右侧，垂直居中对齐文字块。 */
  .setting-row-inline {
    flex-direction: row;
    flex-wrap: nowrap !important;
    align-items: center !important;
  }
  .setting-row-inline > div:first-child {
    flex: 1 1 auto !important;
    min-width: 0 !important;
    margin-right: 12px;
  }
  .setting-row-inline > .v-switch,
  .setting-row-inline > .v-chip,
  .setting-row-inline > .v-btn {
    flex: 0 0 auto !important;
    margin-left: 0 !important;
  }
  /* 模块标题行（标题 + 右侧操作按钮）：标题允许收缩换行，按钮不被迫溢出 */
  .section-header {
    flex-wrap: wrap;
    gap: 8px;
  }
  .section-header > div {
    min-width: 0;
  }
  /* 底部操作条：查看看板 / 保存配置 两个按钮在窄屏各占一行 */
  .config-actions {
    flex-wrap: wrap;
    gap: 8px;
  }
  .config-actions .v-btn {
    flex: 1 1 100%;
    margin-left: 0 !important;
  }
}

/* ---- 跨插件依赖标注 ----
   本插件绝大多数功能是自包含的，只有「先尝试生成 strm」需要 P115StrmHelper。
   用统一的视觉语言标出，避免用户把「可选的协作功能」误当成「必须装的前置依赖」，
   也避免反过来：不知道某个字段填了才会启用协作。
   两种底色刻意区分：绿=不依赖任何插件，蓝=需要特定插件。 */
.dep-note {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  font-size: 11px;
  line-height: 1.45;
  padding: 5px 8px;
  border-radius: 6px;
}
.dep-note .v-icon {
  margin-top: 1px;
  flex-shrink: 0;
}
.dep-free {
  color: rgb(var(--v-theme-success));
  background: rgba(var(--v-theme-success), 0.08);
}
.dep-needs-helper {
  color: rgb(var(--v-theme-info));
  background: rgba(var(--v-theme-info), 0.1);
}

/* 依赖边界对照表：一行「本插件独立完成」+ 一行「需要助手」。
   两行并列呈现而非只列依赖项，是因为用户真正要判断的是「我不装它会少什么」。 */
.dep-split {
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  overflow: hidden;
}
.dep-split-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 8px 10px;
  font-size: 12px;
  line-height: 1.5;
}
.dep-split-row + .dep-split-row {
  border-top: 1px solid rgba(var(--v-theme-on-surface), 0.1);
}
.health-item-row, .preflight-item-row {
  border: 1px solid rgba(var(--v-theme-on-surface), 0.12);
  border-radius: 8px;
}
.health-item-row + .health-item-row {
  margin-top: 4px;
}
</style>
