<script setup>
import { computed, ref, watch } from 'vue'
import { useDisplay } from 'vuetify'
import { cloneTask, normalizeTask } from '../utils'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  task: { type: Object, default: () => ({}) },
  sites: { type: Array, default: () => [] },
  downloaders: { type: Array, default: () => [] },
  globalDynamicDelete: { type: Boolean, default: false },
  // 全局阈值文本与下载器独立限额配置字典
  globalDeleteRange: { type: String, default: '' },
  downloaderLimits: { type: Object, default: () => ({}) },
  saving: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'save'])
const display = useDisplay()
const formRef = ref(null)
const activeTab = ref('base')
const localTask = ref(cloneTask())

const dialogTitle = computed(() => (localTask.value.id ? '编辑刷流任务' : '新建刷流任务'))
const siteName = computed(() => props.sites.find(item => item.value === Number(localTask.value.site_id))?.title || '未选择')
// 仅登记过的站点（如彩虹岛）支持复活区来源，未登记站点不显示相关选项
const renewCapable = computed(
  () => props.sites.find(item => item.value === Number(localTask.value.site_id))?.renew === true
)
const scheduleText = computed(() => localTask.value.cron || `每 ${localTask.value.brush_interval || 10} 分钟`)

// 当前选中的下载器是否单独配了动态删种阈值，直接响应 localTask.downloader 的变化
const scopedDownloaderDeleteRange = computed(() => {
  const name = localTask.value.downloader
  if (!name) return ''
  const limit = (props.downloaderLimits || {})[name] || {}
  return limit.proxy_delete && limit.delete_size_range ? String(limit.delete_size_range) : ''
})

// 删除方式在「按条件删除」与三个阈值来源之间切换，映射到后端的两个字段
const deleteMode = computed({
  get() {
    if (!localTask.value.proxy_delete) return 'none'
    const scope = localTask.value.dynamic_delete_scope
    return ['task', 'global', 'downloader'].includes(scope) ? scope : 'task'
  },
  set(mode) {
    localTask.value.proxy_delete = mode !== 'none'
    if (mode !== 'none') localTask.value.dynamic_delete_scope = mode
  },
})
// 窄屏下拉用：只列出当前可用的来源，并带上各自阈值，避免选到会静默回落成
// 「按条件删除」的选项。宽屏的分段控件则保留置灰，便于看出选项为何不可用。
const deleteModeOptions = computed(() => {
  const options = [{ title: '按条件删除', value: 'none' }]
  if (props.globalDynamicDelete) {
    options.push({ title: `跟随全局（${props.globalDeleteRange} GB）`, value: 'global' })
  }
  if (props.scopedDownloaderDeleteRange) {
    options.push({
      title: `跟随下载器「${localTask.value.downloader || '未选择'}」（${props.scopedDownloaderDeleteRange} GB）`,
      value: 'downloader',
    })
  }
  options.push({ title: '自定义本任务阈值', value: 'task' })
  return options
})
// 所选来源是否仍然可用；全局或下载器配置被关停时任务会静默回落，需要显式提示
const scopeUnavailable = computed(() => {
  if (deleteMode.value === 'task') return !localTask.value.delete_size_range
  if (deleteMode.value === 'global') return !props.globalDynamicDelete
  if (deleteMode.value === 'downloader') return !props.scopedDownloaderDeleteRange
  return false
})
const scopeUnavailableHint = computed(() => {
  if (deleteMode.value === 'task') return '未填写阈值，本任务实际仍按条件删除。'
  if (deleteMode.value === 'global') return '全局动态删种已关闭或未设阈值，本任务实际仍按条件删除。'
  return '该下载器未单独设置动态删种阈值，本任务实际仍按条件删除。'
})

const isQbittorrent = computed(() => {
  const selected = (props.downloaders || []).find(item => (item.value ?? item.title) === localTask.value.downloader)
  return selected?.type === 'qbittorrent'
})
const autoTmmCategory = computed(() => String(localTask.value.qb_category || '').trim())
const autoTmmHint = computed(() => {
  if (!localTask.value.qb_auto_tmm || !isQbittorrent.value) return ''
  if (!autoTmmCategory.value) return '已开启但未填写 qBittorrent 分类：将使用 qBittorrent 默认保存路径。'
  return `已开启：qBittorrent 按分类「${autoTmmCategory.value}」的保存路径管理新种子，任务「保存目录」不再生效。`
})
const autoTmmWarning = computed(() => !autoTmmCategory.value)

// 每次打开弹窗都从服务端任务快照重新创建本地草稿。
watch(
  () => props.modelValue,
  visible => {
    if (!visible) return
    localTask.value = cloneTask(props.task)
    activeTab.value = 'base'
  },
)

// 关闭编辑器并丢弃尚未保存的草稿。
function closeDialog() {
  emit('update:modelValue', false)
}

// 校验必填项后提交标准化任务数据。
async function saveTask() {
  const result = await formRef.value?.validate()
  if (result && !result.valid) return
  emit('save', normalizeTask(localTask.value))
}
</script>

<template>
  <VDialog
    :model-value="modelValue"
    scrollable
    :fullscreen="display.smAndDown.value"
    max-width="74rem"
    @update:model-value="value => emit('update:modelValue', value)"
  >
    <VCard class="brushflow-editor">
      <VToolbar color="transparent" density="comfortable" class="brushflow-editor__toolbar">
        <VToolbarTitle>{{ dialogTitle }}</VToolbarTitle>
        <VSpacer />
        <VBtn color="primary" variant="flat" prepend-icon="mdi-content-save" :loading="saving" @click="saveTask">
          保存任务
        </VBtn>
        <VBtn icon="mdi-close" variant="text" aria-label="关闭" @click="closeDialog" />
      </VToolbar>
      <VDivider />

      <VCardText class="brushflow-editor__body">
        <VForm ref="formRef" class="brushflow-editor__form" @submit.prevent="saveTask">
          <VTabs
            v-model="activeTab"
            :direction="display.mdAndUp.value ? 'vertical' : 'horizontal'"
            color="primary"
            class="brushflow-editor__tabs"
          >
            <VTab value="base" prepend-icon="mdi-calendar-clock">基础与调度</VTab>
            <VTab value="selection" prepend-icon="mdi-filter-cog-outline">选种规则</VTab>
            <VTab value="limits" prepend-icon="mdi-gauge">运行限额</VTab>
            <VTab value="delete" prepend-icon="mdi-delete-clock-outline">删种规则</VTab>
            <VTab value="advanced" prepend-icon="mdi-tune-variant">高级</VTab>
          </VTabs>

          <VDivider :vertical="display.mdAndUp.value" />

          <VWindow v-model="activeTab" :touch="false" class="brushflow-editor__window">
            <VWindowItem value="base">
              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">任务身份</div>
                    <div class="text-body-2 text-medium-emphasis">每个任务绑定一个站点和下载器</div>
                  </div>
                  <VChip size="small" color="primary" variant="tonal">必填</VChip>
                </header>
                <VRow>
                  <VCol cols="12" md="6">
                    <VTextField
                      v-model="localTask.name"
                      label="任务名称"
                      :rules="[value => !!String(value || '').trim() || '请输入任务名称']"
                    />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VSelect
                      v-model="localTask.site_id"
                      :items="sites"
                      label="站点"
                      :rules="[value => !!value || '请选择站点']"
                    />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VSelect
                      v-model="localTask.downloader"
                      :items="downloaders"
                      label="下载器"
                      :rules="[value => !!value || '请选择下载器']"
                    />
                  </VCol>
                  <VCol cols="12">
                    <VTextField v-model="localTask.save_path" label="保存目录" placeholder="留空使用下载器默认目录" />
                    <div
                      v-if="localTask.qb_auto_tmm && isQbittorrent"
                      class="text-body-2 text-medium-emphasis mt-1"
                    >
                      自动 Torrent 管理已开启，此目录对本任务新种子不再生效
                    </div>
                  </VCol>
                </VRow>
                <div class="editor-switches">
                  <VSwitch v-model="localTask.enabled" label="启用任务" color="primary" hide-details inset />
                  <VSwitch v-model="localTask.notify" label="发送通知" color="primary" hide-details inset />
                </div>
              </section>

              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">刷新计划</div>
                    <div class="text-body-2 text-medium-emphasis">刷流刷新和下载状态检查分别调度</div>
                  </div>
                </header>
                <VRow>
                  <VCol cols="12" md="6">
                    <VTextField
                      v-model.number="localTask.brush_interval"
                      type="number"
                      min="1"
                      max="1440"
                      label="刷流刷新周期（分钟）"
                    />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VTextField
                      v-model.number="localTask.check_interval"
                      type="number"
                      min="1"
                      max="1440"
                      label="状态检查周期（分钟）"
                    />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VTextField v-model="localTask.cron" label="CRON 表达式" placeholder="留空使用固定刷新周期" />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VTextField
                      v-model="localTask.active_time_range"
                      label="开启时间段"
                      placeholder="如 00:00-08:00"
                    />
                  </VCol>
                </VRow>
              </section>

              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">站点分享率控制</div>
                    <div class="text-body-2 text-medium-emphasis">根据最新站点统计自动等待或恢复刷流</div>
                  </div>
                </header>
                <VSwitch
                  v-model="localTask.site_ratio_control"
                  label="启用站点分享率控制"
                  color="primary"
                  hide-details
                  inset
                />
                <VRow v-if="localTask.site_ratio_control">
                  <VCol cols="12" md="6">
                    <VTextField
                      v-model.number="localTask.site_ratio_target"
                      type="number"
                      min="0.01"
                      step="0.01"
                      label="目标分享率"
                      :rules="[value => Number(value) > 0 || '请输入大于 0 的目标分享率']"
                    />
                  </VCol>
                </VRow>
              </section>
            </VWindowItem>

            <VWindowItem value="selection">
              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">来源与促销</div>
                    <div class="text-body-2 text-medium-emphasis">沿用站点列表页或 RSS 获取链路</div>
                  </div>
                </header>
                <VRow>
                  <VCol cols="12" md="6">
                    <VSelect
                      v-model="localTask.freeleech"
                      label="促销"
                      :items="[
                        { title: '全部（包括普通）', value: '' },
                        { title: '免费', value: 'free' },
                        { title: '2X 免费', value: '2xfree' },
                      ]"
                    />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VSelect
                      v-model="localTask.hr"
                      label="排除 H&R"
                      :items="[
                        { title: '是', value: 'yes' },
                        { title: '否', value: 'no' },
                      ]"
                    />
                  </VCol>
                </VRow>
                <div class="editor-switches">
                  <VSwitch v-model="localTask.rss_support" label="使用 RSS" color="primary" hide-details inset />
                  <VSwitch
                    v-if="renewCapable"
                    v-model="localTask.renew_support"
                    label="刷复活区种子"
                    color="primary"
                    hide-details
                    inset
                  />
                  <VSwitch v-model="localTask.except_subscribe" label="排除订阅" color="primary" hide-details inset />
                  <VSwitch v-model="localTask.site_hr_active" label="全站 H&R" color="primary" hide-details inset />
                  <VSwitch v-model="localTask.strict_admission" label="严格准入（仅 qB，禁用自动删除）" color="primary" hide-details inset />
                </div>
                <VRow v-if="renewCapable && localTask.renew_support">
                  <VCol cols="12" md="6">
                    <VTextField
                      v-model.number="localTask.free_remain_min"
                      label="免费剩余时间下限（小时）"
                      type="number"
                      min="0"
                      step="any"
                      hint="支持小数，如 6 天 23 小时 50 分 = 167.83"
                      hide-details="auto"
                      persistent-placeholder
                      placeholder="留空不限制"
                    />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VTextField
                      v-model.number="localTask.free_remain_max"
                      label="免费剩余时间上限（小时）"
                      type="number"
                      min="0"
                      step="any"
                      hint="支持小数，如 6 天 23 小时 50 分 = 167.83"
                      hide-details="auto"
                      persistent-placeholder
                      placeholder="留空不限制"
                    />
                  </VCol>
                </VRow>
                <template v-if="localTask.strict_admission">
                  <VAlert type="info" variant="tonal" density="compact">
                    仅允许免费种子，必须排除订阅。全站考核需关闭排除 H&amp;R，已有一项即暂停新增。其他任务需排除 H&amp;R 且有明确的免考核标签。
                  </VAlert>
                  <VTextField v-model.number="localTask.min_free_minutes" type="number" min="1" label="最少剩余免费分钟（必填）" />
                  <VTextField v-if="!localTask.site_hr_active" v-model="localTask.non_hr_label" label="站点明确免考核的标签（精确匹配）" />
                </template>
              </section>

              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">候选过滤</div>
                    <div class="text-body-2 text-medium-emphasis">范围字段支持单值或“最小值-最大值”</div>
                  </div>
                </header>
                <VRow>
                  <VCol cols="12" md="4">
                    <VTextField v-model="localTask.size" label="种子大小（GB）" placeholder="10-80" />
                  </VCol>
                  <VCol cols="12" md="4">
                    <VTextField v-model="localTask.seeder" label="做种人数" placeholder="1-10" />
                  </VCol>
                  <VCol cols="12" md="4">
                    <VTextField v-model="localTask.pubtime" label="发布时间（分钟）" placeholder="5-120" />
                  </VCol>
                  <VCol cols="12" md="4">
                    <VTextField v-model.number="localTask.timezone_offset" type="number" label="站点时区偏移（小时）" />
                  </VCol>
                  <VCol cols="12" md="8">
                    <VTextField v-model="localTask.include" label="包含规则" placeholder="支持正则表达式" />
                  </VCol>
                  <VCol cols="12">
                    <VTextField v-model="localTask.exclude" label="排除规则" placeholder="支持正则表达式" />
                  </VCol>
                </VRow>
              </section>
            </VWindowItem>

            <VWindowItem value="limits">
              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">新增任务上限</div>
                    <div class="text-body-2 text-medium-emphasis">达到任一上限后停止为当前任务新增种子</div>
                  </div>
                </header>
                <VRow>
                  <VCol cols="12" md="6">
                    <VTextField v-model.number="localTask.disksize" type="number" min="0" label="保种体积（GB）" />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VTextField v-model.number="localTask.maxdlcount" type="number" min="0" label="同时下载任务数" />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VTextField v-model.number="localTask.maxupspeed" type="number" min="0" label="总上传带宽（KB/s）" />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VTextField v-model.number="localTask.maxdlspeed" type="number" min="0" label="总下载带宽（KB/s）" />
                  </VCol>
                </VRow>
              </section>
              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">单种限速</div>
                    <div class="text-body-2 text-medium-emphasis">只作用于当前任务新添加的种子</div>
                  </div>
                </header>
                <VRow>
                  <VCol cols="12" md="6">
                    <VTextField v-model.number="localTask.up_speed" type="number" min="0" label="上传限速（KB/s）" />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VTextField v-model.number="localTask.dl_speed" type="number" min="0" label="下载限速（KB/s）" />
                  </VCol>
                </VRow>
              </section>
            </VWindowItem>

            <VWindowItem value="delete">
              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">删除方式</div>
                    <div class="text-body-2 text-medium-emphasis">
                      在已开启的阈值来源中选一个；全局未启用时该选项不可选，下载器未单独配置阈值时同理。
                    </div>
                  </div>
                </header>
                <!-- 窄屏放下四个分段按钮会溢出，改用下拉；宽屏保持原生分段控件观感。
                     断点取 lg 而非 sm：手机浏览器开「桌面版网站」时视口约 980px，
                     smAndDown（<960）不成立，仍会走分段控件被裁掉第 4 项。 -->
                <VSelect
                  v-if="!display.lgAndUp.value"
                  v-model="deleteMode"
                  label="删除方式"
                  :items="deleteModeOptions"
                  item-title="title"
                  item-value="value"
                />
                <VBtnToggle v-else v-model="deleteMode" mandatory color="primary" divided>
                  <VBtn :value="'none'">按条件删除</VBtn>
                  <VBtn :value="'global'" :disabled="!globalDynamicDelete">跟随全局</VBtn>
                  <VBtn :value="'downloader'" :disabled="!scopedDownloaderDeleteRange">跟随下载器</VBtn>
                  <VBtn :value="'task'">自定义</VBtn>
                </VBtnToggle>
                <VRow v-if="deleteMode === 'task'">
                  <VCol cols="12">
                    <VTextField
                      v-model="localTask.delete_size_range"
                      label="本任务动态删种阈值（GB）"
                      placeholder="如 350-500"
                      hint="达到上限后删到下限；单值表示原地反复删到该值。留空则本任务按条件删除"
                      persistent-hint
                    />
                  </VCol>
                </VRow>
                <div v-else-if="deleteMode === 'global'" class="text-body-2 text-medium-emphasis">
                  使用全局动态删种阈值 <strong>{{ globalDeleteRange }}</strong> GB 统一判定。
                </div>
                <div v-else-if="deleteMode === 'downloader'" class="text-body-2 text-medium-emphasis">
                  使用下载器「{{ localTask.downloader || '未选择' }}」的阈值
                  <strong>{{ scopedDownloaderDeleteRange }}</strong> GB 独立判定。
                </div>
                <div v-else class="text-body-2 text-medium-emphasis">
                  不参与体积删种，只按下方触发条件删除。
                </div>
                <VAlert v-if="scopeUnavailable" type="warning" variant="tonal" density="compact">
                  {{ scopeUnavailableHint }}
                </VAlert>
              </section>
              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">触发条件</div>
                    <div class="text-body-2 text-medium-emphasis">普通模式满足任一条件即删除</div>
                  </div>
                </header>
                <VRow>
                  <VCol cols="12" md="4">
                    <VTextField v-model.number="localTask.seed_time" type="number" min="0" label="做种时间（小时）" />
                  </VCol>
                  <VCol cols="12" md="4">
                    <VTextField v-model.number="localTask.hr_seed_time" type="number" min="0" label="H&R 做种时间（小时）" />
                  </VCol>
                  <VCol cols="12" md="4">
                    <VTextField v-model.number="localTask.seed_ratio" type="number" min="0" label="分享率" />
                  </VCol>
                  <VCol cols="12" md="4">
                    <VTextField v-model.number="localTask.seed_size" type="number" min="0" label="上传量（GB）" />
                  </VCol>
                  <VCol cols="12" md="4">
                    <VTextField v-model.number="localTask.download_time" type="number" min="0" label="下载超时（小时）" />
                  </VCol>
                  <VCol cols="12" md="4">
                    <VTextField v-model.number="localTask.seed_inactivetime" type="number" min="0" label="未活动时间（分钟）" />
                  </VCol>
                  <VCol cols="12" md="4">
                    <VTextField v-model.number="localTask.seed_avgspeed" type="number" min="0" label="平均上传速度（KB/s）" />
                  </VCol>
                  <VCol cols="12" md="8">
                    <VTextField v-model="localTask.delete_except_tags" label="删除排除标签" />
                  </VCol>
                </VRow>
                <VSwitch
                  v-model="localTask.del_no_free"
                  label="删除促销过期的未完成下载"
                  color="primary"
                  hide-details
                  inset
                />
              </section>
            </VWindowItem>

            <VWindowItem value="advanced">
              <section class="editor-section">
                <header class="editor-section__head">
                  <div>
                    <div class="text-subtitle-1 font-weight-medium">下载器适配</div>
                    <div class="text-body-2 text-medium-emphasis">保留原有分类、提示跳过和自动归档能力</div>
                  </div>
                </header>
                <VRow>
                  <VCol cols="12" md="6">
                    <VTextField v-model="localTask.qb_category" label="qBittorrent 分类" />
                  </VCol>
                  <VCol cols="12" md="6">
                    <VTextField v-model.number="localTask.auto_archive_days" type="number" min="0" label="自动归档天数" />
                  </VCol>
                  <VCol cols="12">
                    <VTextField
                      v-model="localTask.tag"
                      label="下载器标签（可选）"
                      placeholder="默认：刷流-站点名"
                      hint="下载器中的种子标签，留空自动使用「刷流-站点名」；同一站点存在多个任务时请设置为不同标签"
                      persistent-hint
                    />
                  </VCol>
                </VRow>
                <div class="editor-switches">
                  <VSwitch
                    v-model="localTask.qb_auto_tmm"
                    label="自动 Torrent 管理"
                    color="primary"
                    hide-details
                    inset
                    :disabled="!isQbittorrent"
                  />
                  <VSwitch v-model="localTask.site_skip_tips" label="自动跳过下载提示" color="primary" hide-details inset />
                </div>
                <div v-if="!isQbittorrent" class="text-body-2 text-medium-emphasis">仅 qBittorrent 下载器生效</div>
                <div
                  v-else-if="autoTmmHint"
                  class="text-body-2"
                  :class="autoTmmWarning ? 'text-warning' : 'text-medium-emphasis'"
                >
                  {{ autoTmmHint }}
                </div>
              </section>
            </VWindowItem>
          </VWindow>

          <VSheet tag="aside" class="brushflow-editor__summary">
            <div class="text-subtitle-1 font-weight-medium">配置摘要</div>
            <dl>
              <div><dt>站点</dt><dd>{{ siteName }}</dd></div>
              <div><dt>下载器</dt><dd>{{ localTask.downloader || '未选择' }}</dd></div>
              <div><dt>刷新</dt><dd>{{ scheduleText }}</dd></div>
              <div><dt>检查</dt><dd>每 {{ localTask.check_interval || 5 }} 分钟</dd></div>
              <div><dt>时段</dt><dd>{{ localTask.active_time_range || '全天' }}</dd></div>
              <div><dt>目标分享率</dt><dd>{{ localTask.site_ratio_control ? localTask.site_ratio_target || '未设置' : '关闭' }}</dd></div>
              <div><dt>促销</dt><dd>{{ localTask.freeleech === '2xfree' ? '2X 免费' : localTask.freeleech === 'free' ? '免费' : '全部' }}</dd></div>
              <div><dt>保种上限</dt><dd>{{ localTask.disksize ? `${localTask.disksize} GB` : '不限' }}</dd></div>
              <div>
                <dt>删除</dt>
                <dd v-if="deleteMode === 'task' && localTask.delete_size_range">
                  本任务阈值 {{ localTask.delete_size_range }} GB
                </dd>
                <dd v-else-if="deleteMode === 'task'">本任务阈值（未填）</dd>
                <dd v-else-if="deleteMode === 'global'">跟随全局阈值</dd>
                <dd v-else-if="deleteMode === 'downloader'">跟随下载器阈值</dd>
                <dd v-else>按条件删除</dd>
              </div>
            </dl>
          </VSheet>
        </VForm>
      </VCardText>
    </VCard>
  </VDialog>
</template>

<style scoped>
.brushflow-editor {
  max-block-size: min(90dvh, 58rem);
}

.brushflow-editor__toolbar {
  flex: 0 0 auto;
  padding-inline: 8px;
  z-index: 4;
  backdrop-filter: blur(var(--transparent-blur, 0px));
  background-color: rgba(var(--v-theme-surface), var(--transparent-opacity-heavy, 1));
}

.brushflow-editor__body {
  padding: 0;
}

.brushflow-editor__form {
  display: grid;
  grid-template-columns: 12rem auto minmax(0, 1fr) minmax(12rem, 0.34fr);
  min-block-size: 34rem;
}

.brushflow-editor__tabs {
  padding: 12px 8px;
}

.brushflow-editor__window {
  min-inline-size: 0;
  padding: 20px;
}

.editor-section {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.editor-section + .editor-section {
  margin-block-start: 28px;
  padding-block-start: 24px;
  border-block-start: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}

.editor-section__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.editor-switches {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
}

.brushflow-editor__summary {
  padding: 20px 16px;
  border-inline-start: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
}

.brushflow-editor__summary dl {
  display: grid;
  gap: 12px;
  margin: 18px 0 0;
}

.brushflow-editor__summary dl > div {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}

.brushflow-editor__summary dt {
  color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity));
}

.brushflow-editor__summary dd {
  margin: 0;
  text-align: end;
  overflow-wrap: anywhere;
}

@media (max-width: 959px) {
  .brushflow-editor {
    max-block-size: none;
  }

  .brushflow-editor__form {
    grid-template-columns: 1fr;
    min-block-size: 0;
  }

  .brushflow-editor__tabs {
    max-inline-size: 100%;
    padding-block: 0;
    overflow-x: auto;
  }

  .brushflow-editor__window {
    padding: 16px;
  }

  .brushflow-editor__summary {
    border-inline-start: 0;
    border-block-start: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  }
}

@media (max-width: 599px) {
  .brushflow-editor__toolbar :deep(.v-toolbar-title) {
    font-size: 1rem;
  }

  .brushflow-editor__toolbar :deep(.v-btn__content) {
    white-space: normal;
  }

}
</style>
