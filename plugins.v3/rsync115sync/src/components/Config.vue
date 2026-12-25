<template>
  <!-- ⚠️ 根 div 的 `h-100` 与看板同源，是**承重的**。
       宿主的配置弹窗是 `<VDialog scrollable>` → `<VCard>` → `<VCardText class="pa-0">`，
       那一层 v-card-text 才是默认的滚动容器。根 div 若没有确定高度，
       下面 v-card 的 `h-100` 就解析成 `auto`，于是：
         · `.config-body` 的 `flex-grow + overflow-y` 拿不到确定高度 ⇒ 永不滚动；
         · 滚动实际发生在外层宿主容器里 ⇒ 标题栏（连同里面的「高级设置」开关）
           和底部保存按钮**一起被滚走**，用户想展开高级区得先滚回顶部。
       补上 `h-100` 后卡片自己成为滚动容器，标题栏与操作栏是滚动区之外的同级
       flex 项（`flex: none`），天然固定 —— 不需要 `position: sticky`，
       而且**也不能**用它：卡片的 `overflow-hidden`（圆角裁剪所需）会成为
       sticky 的最近滚动容器，而它自身不滚，sticky 会完全失效。 -->
  <div class="plugin-config h-100">
    <v-card class="d-flex flex-column h-100 radius-lg overflow-hidden config-main-card" elevation="0" variant="outlined">

      <!-- 顶部标题栏 -->
      <v-card-item class="header-surface header-card-item card-pad-x py-4">
        <template #prepend>
          <div class="header-icon-box mr-3">
            <v-icon color="primary" size="22">mdi-cloud-sync</v-icon>
          </div>
        </template>
        <div>
          <v-card-title class="text-subtitle-1 font-weight-bold pa-0 d-flex align-center">
            115 网盘同步配置
            <v-chip size="x-small" color="primary" variant="tonal" class="ml-2 font-weight-bold">v1.1.3</v-chip>
          </v-card-title>
          <div class="header-subtitle text-caption text-medium-emphasis">设定 CD2 挂载目录映射、入库冷却缓冲策略与防假死参数</div>
        </div>
        <template #append>
          <!-- 「显示高级设置」放在标题栏而不是单独一张卡片：
               它只是一个阅读辅助开关，不是配置项 —— 单独占一整张卡片会挤掉
               首屏近 80px 的高度，而且位置比「启用同步助手」还显眼，
               让新用户以为它是必须先做的决定。
               ⚠️ 用 title 属性而非 v-tooltip：这里的空间窄，tooltip 在移动端
               需要长按，而标签本身在窄屏会被隐藏（见下方 .adv-label）。 -->
          <div class="d-flex align-center ga-2 mr-1">
            <span class="adv-label text-caption text-medium-emphasis">高级设置</span>
            <v-switch
              v-model="showAdvanced"
              color="primary"
              inset
              hide-details
              density="compact"
              class="adv-switch flex-shrink-0"
              title="显示调度周期、超时、限流、strm 等调优参数"
            ></v-switch>
          </div>
          <v-btn icon variant="text" size="small" class="radius-sm close-btn" @click="notifyClose">
            <v-icon size="18">mdi-close</v-icon>
            <v-tooltip activator="parent" location="bottom">关闭配置</v-tooltip>
          </v-btn>
        </template>
      </v-card-item>

      <!-- 保存成功/失败提示：固定悬浮在视口顶部，不随表单滚动。
           此前提示条夹在标题栏与表单主体之间，表单很长时用户滚到下方点保存，
           提示出现在滚动区顶部之外，必须滑回最上面才能看到。
           用 Teleport 挂到 body，避免宿主弹窗过渡期间的 transform 改变 fixed 的定位基准。 -->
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

      <!-- 表单主体滚动区 -->
      <v-card-text class="config-body card-pad-x py-4 overflow-y-auto">
        <!-- ⚠️ 「显示高级设置」的开关已移到标题栏（见 #append）。
             它此前单独占一整张 settings-group-card，位于首屏第二显眼的位置 ——
             而它只是一个阅读辅助开关，不是配置项。 -->

        <!-- 模块 1：基础开关 -->
        <div class="settings-group-card radius-lg overflow-hidden mb-4">
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">启用同步助手</div>
              <div class="text-caption text-medium-emphasis">总控主开关，开启后生效定时轮询与入库监听</div>
            </div>
            <v-switch v-model="config.enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>

          <!-- ⚠️ 这三个 setting-row 的说明必须保持**一两行**。
               它们与右侧控件同处一个 space-between 横排，而文字列若长到拒绝收缩，
               就会把控件挤成一条缝甚至挤出可视区（此前「源端扫描 Cron」那条四行说明
               就是这么把输入框挡住的）。详细语义写在模块顶部的 alert 里 ——
               卡片内只留"这一项是干什么的"一句话。详见 §4.0g ②/⑤。 -->
          <!-- ⚠️ 文案红线：这里曾写「Webhook 与源端扫描共用的总闸」——**与后端不符**。
               listen_transfer 只拦 webhook 入库那条路（on_webhook_message /
               webhook_parser），源端游标扫描只看 source_scan_enabled，与本开关无关。
               照旧文案关掉本开关，扫描照跑 —— 用户以为全停了，实际没有。
               v0.6.0 按实际行为改写，并明确扫描另有开关。 -->
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3">
            <div>
              <div class="font-weight-bold text-body-2">启用入库监听</div>
              <div class="text-caption text-medium-emphasis">Webhook 入库监听的总闸，源端扫描另有开关</div>
            </div>
            <v-switch v-model="config.listen_transfer" color="primary" inset hide-details density="compact"></v-switch>
          </div>

          <!-- Webhook 接入说明：**挂在「启用入库监听」这一项下面** ——
               那个开关管的就是这条来源能不能进来，接入方式紧跟着它读才顺。

               ⚠️ 样式必须与页面其它说明块**完全一致**（v-alert type="info" variant="tonal"）。
               这里曾用过自制的 `.sub-note`（灰底 + 左侧竖线）来表达"从属关系"，
               代价是它在一片蓝色说明块里显得像是另一种东西 —— 用户直接指出
               「样式和其它描述模块不一样，其他是蓝色的」。层级已经由**位置**
               表达（紧跟在所属开关之后），不需要再靠换一套配色去强调。 -->
          <div class="row-pad-x pb-3" v-show="showAdvanced">
            <CollapsibleNote title="怎么把入库推给本插件（Webhook）" class="mb-0">
    在发送端（自建脚本、下载器回调等）把地址指向平台 webhook 入口，并带上本插件的收件人标识：
                  <br>
                  <!-- ⚠️ 这个地址必须允许换行，否则它是**整页最长的一串不可断字符**
                       （约 80 字符无空格），会把所在行撑出卡片宽度，而卡片是
                       overflow-hidden —— 右侧内容（含同一模块里 cron 输入框那一列）
                       会被整条裁掉。`word-break: break-all` 让它在任意字符处折行。 -->
                  <code class="wrap-anywhere">http://&lt;moviepilot地址&gt;:3001/api/v1/webhook/?token=&lt;API_TOKEN&gt;&amp;source=rsync115sync</code>
                  <br>
                  也可以改用请求头 <code>X-Webhook-Target: rsync115sync</code>。
                  <b>这个值必须是 <code>rsync115sync</code></b> —— 填成别的（包括 <code>emby</code>）
                  本插件都不会处理，那些报文归平台自己的解析器管。
                  <br>
                  本插件没有任何需要在这里配置的项：只认上面这个标识，其余来源一概不监听
                  （这是<b>有意的设计</b>，不是待办 —— 媒体服务器自己的入库归平台处理）。
                  <br>
                  推送内容支持单个文件路径或目录（目录会自动展开），事件请用<b>入库类</b>
                  （如 <code>library.new</code>）—— 播放类事件会被自动忽略，填了也不会误触发上传。
          </CollapsibleNote>
          </div>

          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-t">
            <div>
              <div class="font-weight-bold text-body-2">
                源端扫描入库
                <v-chip size="x-small" color="primary" variant="tonal" class="ml-1 font-weight-bold">主通道</v-chip>
              </div>
              <div class="text-caption text-medium-emphasis">遍历本地源目录发现新入库，不依赖任何外部通知</div>
            </div>
            <v-switch v-model="config.source_scan_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>

          <!-- 通知总开关：后端 `notify` 早已参与 `_notify` 判定，但此前界面上
               没有入口 —— 想「先静音观察几天」只能改配置文件。放在基础区是因为
               它和「启用同步助手」同属「要不要用」的决策，不是调优参数。 -->
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-t">
            <div>
              <div class="font-weight-bold text-body-2">发送通知</div>
              <div class="text-caption text-medium-emphasis">同步结果、疑似异常与催办提醒的推送总开关</div>
            </div>
            <v-switch v-model="config.notify" color="primary" inset hide-details density="compact"></v-switch>
          </div>

          <!-- ⚠️ 这一行**刻意不用横排**（不加 justify-space-between / align-center）。
               它是「标签在上、输入框在下」的纵向排布 —— 因为没有横排，
               就不存在"文字把输入框挤掉"这件事，与文字多长、窗口多宽都无关。
               前三次我都在调 flex 宽度分配（减字数、加 wrap、加 basis），
               都没解决；改用不依赖 flex 计算的排布后，挤压在结构上不可能发生。 -->
          <div class="setting-row setting-row-stacked row-pad-x py-3" v-show="showAdvanced">
            <div>
              <div class="font-weight-bold text-body-2">源端扫描 Cron 规则</div>
              <div class="text-caption text-medium-emphasis">多久扫一轮（默认 30 分钟）</div>
            </div>
            <v-text-field
              v-model="config.source_scan_cron"
              variant="outlined"
              density="compact"
              hide-details
              placeholder="*/30 * * * *"
              class="mt-2 max-field"
            ></v-text-field>
          </div>

          <!-- 入库发现的完整语义集中在这里（卡片内只留一句话，见上） -->
          <div class="row-pad-x pb-3" v-show="showAdvanced">
            <CollapsibleNote title="入库是怎么被发现的" class="mb-0">
    本插件有<b>两条</b>入库来源，分工是刻意的：
                  <div class="mt-1">
                    <b>① 源端扫描 —— 主通道，完整性的唯一承担者。</b>
                    按上面的 cron 遍历各映射的本地源目录，把「修改时间晚于上次成功扫描时刻」的文件纳入冷却队列。
                    整理入库、手动放进媒体库、外部工具搬入，以及插件重载期间发生的入库，它都能看见。
                    <b>每轮只做本地目录遍历，不访问 115 挂载点，不消耗上传配额、不触发风控。</b>
                    扫得更勤<b>不会</b>让文件更早上传（进队列后还要等满冷却），只是让它更早进队列。
                  </div>
                  <div class="mt-1">
                    <b>② Webhook —— 加速器，不承担完整性。</b>
                    发送端主动通知（接入方式见上方「怎么把入库推给本插件」）。它让文件早一点进队列，
                    但即使整条失效，扫描也会在下一轮把同一个文件捞回来（去重由队列幂等保证）。
                  </div>
                  <div class="mt-1">
                    两个开关各管一条路：<b>关闭「启用入库监听」只停 Webhook 通知</b>，
                    主通道不受它影响 —— 源端扫描只看「源端扫描入库」自己的开关。
                    仅关闭「源端扫描入库」则只剩 Webhook 一条路 ——
                    那时手动放入、外部搬入，以及 webhook 配置出问题时的入库都会静默丢失。
                  </div>
          </CollapsibleNote>
          </div>
        </div>

        <!-- 模块 2：同步目录映射列表 -->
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

        <!-- 字段说明集中在本模块顶部。卡片内只留"这里填什么"的极短提示 ——
             说明散在每个输入框的 hint 里时，用户要滚动才能拼出完整语义，
             而且同一句话会在每个映射卡片里重复一遍（映射越多越乱）。 -->
        <CollapsibleNote title="每个映射是一对路径：本地源目录 → CD2 挂载的 115 目录" class="mb-3">
    插件只同步这些映射内的文件，不会扫描其它位置。
              <div class="mt-2"><b>任务备注名称</b>：会成为文件清单的前缀（如
                <code>电视剧:剧名/剧名 S01E01.mkv</code>）。改名不会导致重复同步，
                但会让旧的异常清单条目失去对应关系，建议一次定好。</div>
              <div class="mt-1"><b>本地源目录</b>：NAS 上的媒体目录，需在容器内可访问。</div>
              <div class="mt-1"><b>CD2 挂载 115 目录</b>：上面对应的网盘目标目录。</div>
              <div class="mt-1"><b>strm 目录</b>：可选。填了才对该映射启用上传结果交叉验证 ——
                同步成功后进入观察期，到期仍未生成对应 <code>.strm</code> 会标记为「疑似上传异常」。
                看板可先请 STRM 助手补生成（成本低、多半直接解决），确认无效后再删旧重传。
                观察与扫描全程纯本地，<b>零 115 API</b>。
                <b>不依赖 P115StrmHelper</b>：任何会生成 .strm 的插件都可以，
                甚至完全不用插件、只填一个目录也能工作。
                开启下方「复制刮削伴生文件到 strm 目录」时，它也是伴生文件的复制目标目录。</div>
              <div class="mt-1"><b>网盘目录</b>：可选，<b>仅「先尝试生成 strm」</b>用得到。
                填该映射在 115 网盘里的目录（<b>不是</b> CD2 挂载路径）；本地 strm 目录与
                网盘目录是两棵独立的树，无法自动推导，所以要单独填。
                注意助手只接受它自己「全量同步路径」里配置过的网盘路径，填了但助手没配会被拒绝
                （提示路径匹配错误）。<b>依赖 P115StrmHelper</b>；留空只是该映射不能用补生成，
                不影响同步、对账、观察与删旧重传。</div>
              <div class="mt-1"><b>同步所有文件类型</b>：关闭时只传下方「同步的扩展名」白名单里的文件
                （推荐）；开启后该映射下的 nfo、图片等一律上传。开启后还有一个区别：
                收到「推来单个文件」的通知时，同目录下的其它文件会一并入队（不递归子目录）——
                否则「全都要上传」就变成了「只传被点到名的那一个」。</div>
              <div class="mt-1"><b>确认成功后删除源文件</b>：可选，仅对本地中转库映射开启。
                开启且配置了 strm 目录后，等该目录下所有视频的 <code>.strm</code> 都生成
                （确认上传成功），自动删除中转目录里的视频、字幕、nfo、图片等源文件并清理空目录；
                缺少 strm 目录时不会生效。云端目标文件与 strm 文件不会被删除。</div>
          </CollapsibleNote>

        <div class="settings-group-card radius-lg overflow-hidden pa-4 mb-4">
          <v-row density="compact">
            <v-col cols="12">
              <div class="stacked-label text-caption text-medium-emphasis">刮削文件扩展名（逗号分隔，对所有开启「复制刮削伴生文件到 strm 目录」的映射全局生效）</div>
              <v-text-field
                v-model="config.sidecar_copy_extensions"
                variant="outlined"
                density="compact"
                placeholder="jpg,png,nfo,srt,ass,ssa"
                hint="留空回退默认 jpg,png,nfo,srt,ass,ssa；strm 会被忽略（不会覆盖指针文件）。按源目录相对路径复制到对应映射的 strm 目录，只增改不删除。"
                persistent-hint></v-text-field>
            </v-col>
          </v-row>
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
              <v-col cols="12" sm="4">
                <div class="stacked-label text-caption text-medium-emphasis">任务备注名称</div>
                <v-text-field v-model="pair.name" variant="outlined" density="compact" placeholder="例如：电影/电视剧"></v-text-field>
              </v-col>
              <v-col cols="12" sm="4">
                <div class="stacked-label text-caption text-medium-emphasis">本地源目录</div>
                <v-text-field v-model="pair.src" variant="outlined" density="compact" placeholder="/volume3/HomeTheater/emby/TV"></v-text-field>
              </v-col>
              <v-col cols="12" sm="4">
                <div class="stacked-label text-caption text-medium-emphasis">CD2 挂载 115 目录</div>
                <v-text-field v-model="pair.dest" variant="outlined" density="compact" placeholder="/volume2/CloudNAS/115/TV"></v-text-field>
              </v-col>
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">strm 目录（可选，用于上传结果交叉验证 / 刮削文件复制目标）</div>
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
                  已启用：跟随源端扫描，把上方全局扩展名对应的文件按相对路径复制到 strm 目录，首次从当天 0 点开始，只增改不删除；失败会在下一轮重试，结果查看插件日志。
                  <div v-if="pair.cleanup_source" class="text-warning mt-1">
                    提示：本映射同时开启了「确认成功后删除源文件」。清理会在确认上传成功后删除源目录中的 nfo、图片和字幕，可能早于下一轮伴生文件复制执行，导致伴生文件未复制到 strm 目录；建议只开其中一项。
                  </div>
                </div>
              </v-col>
            </v-row>
              </div>
            </v-window-item>
          </v-window>
        </div>
        <div v-else class="empty-hint-box text-center py-6 radius-lg mb-4 text-caption text-disabled">
          暂未配置任何目录映射，点击上方按钮添加你的本地媒体目录与 CD2 挂载路径
        </div>

        <!-- 模块 3：入库冷却缓冲与定时策略 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center mb-2">
          <v-icon size="18" color="primary" class="mr-1">mdi-timer-sand</v-icon>
          入库冷却缓冲与调度
        </div>
        <div class="settings-group-card radius-lg overflow-hidden pa-4 mb-4">
          <v-row density="comfortable">
            <v-col cols="12">
              <div class="stacked-label text-caption text-medium-emphasis">入库冷却延迟时长 (小时)</div>
              <v-text-field
                v-model.number="config.delay_hours"
                type="number"
                step="0.5"
                min="0"
                variant="outlined"
                density="compact"
                suffix="小时"
                hint="入库后等 N 小时再上传：留足字幕与刮削时间，并避开「文件还在写」的时段。建议 4~6 小时；0 表示不等待"
                persistent-hint></v-text-field>
            </v-col>
            <v-col cols="12" v-show="showAdvanced">
              <div class="stacked-label text-caption text-medium-emphasis">定时检查 Cron 规则</div>
              <v-text-field
                v-model="config.cron"
                variant="outlined"
                density="compact"
                placeholder="0 */2 * * *"
                hint="多久巡检一次。到期文件按限流规则分批上传；本轮无到期文件时才续跑补传队列"
                persistent-hint></v-text-field>
            </v-col>
          </v-row>
        </div>

        <!-- 模块 3.5：上传失败自动重试（v0.8.1） -->
        <!-- 首屏：它决定「失败文件会不会被放下」，属于「判据松紧直接影响后果」那一类；
             开关与次数上限必须同屏，绝不能开关在首屏、次数藏在高级区。 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center mb-2">
          <v-icon size="18" color="primary" class="mr-1">mdi-refresh-auto</v-icon>
          上传失败自动重试
        </div>
        <div class="settings-group-card radius-lg overflow-hidden pa-4 mb-4">
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-2">
            <div>
              <div class="font-weight-bold text-body-2">上传失败自动重试</div>
              <div class="text-caption text-medium-emphasis">传不上去的文件最多自动重试 N 次，仍失败就停下来单独告警，等你人工处理</div>
            </div>
            <v-switch v-model="config.auto_retry_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>
          <v-row v-if="config.auto_retry_enabled" density="comfortable" class="mt-2">
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">自动重试次数上限</div>
              <v-text-field
                v-model.number="config.auto_retry_limit"
                type="number"
                min="1"
                max="9"
                variant="outlined"
                density="compact"
                suffix="次"
                hint="首次失败后最多自动重试这么多次；达到上限即停止并告警，手动重试会重新计数"
                persistent-hint></v-text-field>
            </v-col>
          </v-row>
          <div class="text-caption text-medium-emphasis row-pad-x pb-2" v-if="!config.auto_retry_enabled">
            当前<b>未开启</b>：失败的文件会一直自动重试，不会停下来单独告警。开启后可按次数设上限。
          </div>
        </div>

        <!-- 模块 4：高级过滤与防假死参数 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center mb-2" v-show="showAdvanced">
          <v-icon size="18" color="primary" class="mr-1">mdi-shield-check-outline</v-icon>
          CD2 核心过滤与防假死参数
        </div>
        <div class="settings-group-card radius-lg overflow-hidden pa-4" v-show="showAdvanced">
          <v-row density="compact">
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">rsync I/O 超时 (秒)</div>
              <v-text-field v-model.number="config.rsync_timeout" type="number" variant="outlined" density="compact" hint="网络异常中断时快速失败，防止 FUSE 挂起死锁" persistent-hint></v-text-field>
            </v-col>
            <v-col cols="12" sm="6">
              <div class="stacked-label text-caption text-medium-emphasis">单次任务最大超时 (秒)</div>
              <v-text-field v-model.number="config.task_timeout" type="number" variant="outlined" density="compact" hint="进程超过此时长强制杀死，彻底避免进程僵死" persistent-hint></v-text-field>
            </v-col>
            <v-col cols="12">
              <div class="stacked-label text-caption text-medium-emphasis">排除文件与目录规则 (每行一条，严格继承 sync_115.sh)</div>
              <v-textarea v-model="config.exclude_patterns" variant="outlined" density="compact" rows="3" hint="每行一条，命中即跳过。只作用于源端，无法清理 115 上已有的残留" persistent-hint></v-textarea>
            </v-col>
            <v-col cols="12">
              <div class="stacked-label text-caption text-medium-emphasis">同步的扩展名（逗号分隔，未开启「同步所有文件类型」时生效）</div>
              <v-textarea
                v-model="config.media_extensions"
                variant="outlined"
                density="compact"
                rows="3"
                hint="视频、字幕、音频的扩展名白名单。映射里开启「同步所有文件类型」时本清单不生效"
                persistent-hint></v-textarea>
            </v-col>
          </v-row>
        </div>

        <!-- 模块 5：上传限流与风控退避 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center mb-2 mt-4" v-show="showAdvanced">
          <v-icon size="18" color="primary" class="mr-1">mdi-speedometer-slow</v-icon>
          上传限流与风控退避
        </div>

        <!-- 通俗说明：为什么需要限流，用大白话讲清风控逻辑 -->
        <CollapsibleNote title="为什么需要限流？" class="mb-2" v-show="showAdvanced">
    115 网盘会统计<b>单位时间内上传的文件个数</b>。大量小文件（尤其是字幕、样张）
              在短时间内集中上传最容易被判定为异常流量而触发风控，导致上传被拒绝甚至临时封禁。
              <br>
              本插件用两层限制来避免：<b>单批上限</b>控制一次传输提交多少文件，
              <b>窗口配额</b>控制一段时间内累计上传多少文件。超出的部分不会丢弃，
              会在下一个窗口自动继续，直到全部传完。
          </CollapsibleNote>

        <div class="settings-group-card radius-lg overflow-hidden" v-show="showAdvanced">
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">启用上传限流</div>
              <div class="text-caption text-medium-emphasis">按时间窗口限制上传文件数，防止小文件高频上传触发 115 风控</div>
            </div>
            <v-switch v-model="config.rate_limit_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>

          <!-- 实时换算：把生硬的秒数/个数翻译成用户能直观判断的速率 -->
          <div v-if="config.rate_limit_enabled" class="row-pad-x py-2 batch-bar">
            <div class="d-flex align-center flex-wrap ga-2">
              <v-chip size="small" color="primary" variant="tonal" class="font-weight-bold">
                <v-icon start size="14">mdi-speedometer</v-icon>
                当前速率约 {{ effectiveRateText }}
              </v-chip>
              <span class="text-caption text-medium-emphasis">
                即每 {{ windowHumanText }} 最多上传
                {{ config.upload_max_per_window || 0 }} 个文件
              </span>
            </div>
            <div v-if="rateConfigWarnings.length" class="text-caption text-warning font-weight-medium mt-1">
              <div v-for="(w, i) in rateConfigWarnings" :key="i">⚠️ {{ w }}</div>
            </div>
          </div>
          <div class="row-pad-x py-3">
            <v-row density="compact">
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">单批文件数上限</div>
                <v-text-field
                  v-model.number="config.upload_batch_size"
                  type="number"
                  variant="outlined"
                  density="compact"
                  :disabled="!config.rate_limit_enabled"
                  hint="一次传输最多提交多少个文件。宁小勿大：小文件扎堆时，大批量最容易触发风控。超出部分自动留到下一轮，不会丢失"
                  persistent-hint></v-text-field>
              </v-col>
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">单窗口上传文件数上限</div>
                <v-text-field
                  v-model.number="config.upload_max_per_window"
                  type="number"
                  variant="outlined"
                  density="compact"
                  :disabled="!config.rate_limit_enabled"
                  hint="一个窗口内累计最多上传多少个文件。这是防风控的主要闸门——115 按单位时间内的文件个数判定异常"
                  persistent-hint></v-text-field>
              </v-col>
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">限流窗口时长 (秒)</div>
                <v-text-field
                  v-model.number="config.upload_window_secs"
                  type="number"
                  variant="outlined"
                  density="compact"
                  :disabled="!config.rate_limit_enabled"
                  hint="默认 1800 秒（30 分钟）。窗口结束后额度自动重置，未传完的继续。窗口越短、峰值越高，建议不要低于 300 秒"
                  persistent-hint></v-text-field>
              </v-col>
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">命中风控后退避时长 (秒)</div>
                <v-text-field
                  v-model.number="config.backoff_secs"
                  type="number"
                  variant="outlined"
                  density="compact"
                  :disabled="!config.rate_limit_enabled"
                  hint="一旦命中风控特征，暂停上传这么久再恢复，给 115 侧缓冲时间。默认 3600 秒（1 小时）"
                  persistent-hint></v-text-field>
              </v-col>
              <v-col cols="12">
                <div class="stacked-label text-caption text-medium-emphasis">风控特征关键词 (每行一条，命中即退避)</div>
                <v-textarea
                  v-model="config.rate_limit_keywords"
                  variant="outlined"
                  density="compact"
                  rows="3"
                  :disabled="!config.rate_limit_enabled"
                  hint="从 rsync / CD2 的错误输出里匹配这些关键词，命中即暂停上传并进入退避。每行一条，不区分大小写"
                  persistent-hint></v-textarea>
              </v-col>
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">全量校验冷却 (天)</div>
                <v-text-field
                  v-model.number="config.force_cooldown_days"
                  type="number"
                  variant="outlined"
                  density="compact"
                  hint="全量校验会遍历 115 全部目录，请求量按媒体库文件数计算（可能上万次），因此限频。默认 7 天；0 表示不限制（不建议）"
                  persistent-hint></v-text-field>
              </v-col>
            </v-row>
          </div>
        </div>

        <!-- 模块 6：strm 交叉验证
             ⚠️ 标题与下面那张「核心配置」卡片**不再受 showAdvanced 门控**。
             原因：启用它的入口（映射卡片里的「strm 目录」）就在首屏，用户填了之后
             就以为配完了 —— 而控制它的宽限期、以及决定误报率的 CD2 队列核对
             全都被收在高级区里，界面上根本看不到。一个"建议开启"的保护如果
             找不到开关，等于不存在。
             只有真正调优用的部分（催办时段、依赖说明、补生成前提）仍在高级区。 -->
        <div class="font-weight-bold text-subtitle-2 d-flex align-center mb-2 mt-4">
          <v-icon size="18" color="warning" class="mr-1">mdi-television-classic</v-icon>
          strm 交叉验证
          <v-chip size="x-small" variant="tonal" color="success" class="ml-2 font-weight-bold">
            不依赖任何插件
          </v-chip>
        </div>
        <CollapsibleNote title="它解决的是「假成功」—— 为什么对账看不出来" class="mb-3">
          CD2 改名失败时，挂载视图会显示目标文件
          「存在且大小正常」，而 115 云端其实只有一份改名失败的半成品。此时双向对账
          与 rsync 的 --size-only 都会被蒙蔽，插件从自身视角<b>结构上看不见</b>这种失败。
          <br>
          strm 类插件生成的 .strm 指针文件依据与 CD2 无关，是独立见证人。
          同步成功后文件进入观察期，到期仍未生成对应 .strm 即标记为「疑似上传异常」。
          观察、扫描与判定的全过程都是<b>纯本地文件检查，零 115 API 开销</b>。
          <br>
          <b>启用方式</b>：在上方目录映射中为需要验证的映射填写「strm 目录」，
          留空的映射不启用验证，<b>不影响任何现有行为</b>。
          <br><br>
          <b>发现疑似后怎么处理</b>：「缺 strm」有两种成因，处理成本差很多 ——
          <b>①</b> strm 插件自己漏生成（云端文件其实是好的）；<b>②</b> CD2 改名失败假成功
          （云端只有半成品，必须删旧重传）。插件<b>无法从本地视角区分</b>这两者。
        </CollapsibleNote>

        <!-- 依赖边界对照表：本模块是「核心不依赖、可选增强依赖」的典型，
             分开列出来，避免用户以为整个功能都要装 P115StrmHelper -->
        <div v-if="config.strm_generator !== 'external'" class="dep-split radius-sm mb-3" v-show="showAdvanced">
          <div class="dep-split-row">
            <v-chip size="x-small" color="success" variant="tonal" class="font-weight-bold flex-shrink-0">
              本插件独立完成
            </v-chip>
            <span>
              观察期、主动扫描（全量 / 关键字）、疑似清单、忽略规则、清理无效项、
              <b>删旧重传</b>、状态通知
            </span>
          </div>
          <div class="dep-split-row">
            <v-chip size="x-small" color="info" variant="tonal" class="font-weight-bold flex-shrink-0">
              需要 P115StrmHelper
            </v-chip>
            <span>
              仅「<b>先尝试生成 strm</b>」一项。它请助手按文件所在的网盘目录重新生成
              一次指针文件：生成成功 ⇒ 是情况 ①，<b>无需删旧重传</b>；
              生成后仍无 ⇒ 是情况 ②，此时再删旧重传。
            </span>
          </div>
        </div>

        <CollapsibleNote v-if="config.strm_generator !== 'external'" title="「先尝试生成 strm」的启用前提（两处都要配）" class="mb-3" v-show="showAdvanced">
          <b>①</b> 上方目录映射里为该映射填写「<b>网盘目录</b>」
          （115 网盘里的真实路径，与本地 strm 目录是两棵独立的树，无法自动推导）；
          <br><b>②</b> 该网盘路径必须已在 P115StrmHelper 的<b>「全量同步路径」</b>里配置过 ——
          助手的 <code>/p115_strm</code> 只接受它自己这个列表里的路径，其它字段
          （如「监控生活路径」）里配的目录传过去会被拒绝。
          <br>
          注意这一步会<b>访问 115 网盘</b>（助手按目录遍历云端），因此看板上是手动触发、
          逐目录去重，且单次涉及目录数有上限（超过则整批拒绝，不会自动放大访问量）。
          <b>不配也不影响上面「本插件独立完成」的任何一项</b>。
        </CollapsibleNote>

        <!-- 核心配置卡：**首屏可见**（见上方模块标题的说明）。
             只放"要不要用它"与"判据松紧要多少"这两类决定 ——
             宽限期直接决定误报率，CD2 队列核对直接决定会不会误删正在传的文件，
             两个都不该藏在高级区。 -->
        <div class="settings-group-card radius-lg overflow-hidden">
          <!-- strm 交叉验证总开关：后端 `_strm_check_enabled` 长期存在且会被
               `_strm_check` / 看板扫描检查，但界面上一直没有入口。放在本模块
               最前，语义是「这一整块要不要用」。 -->
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">启用 strm 交叉验证</div>
              <div class="text-caption text-medium-emphasis">
                关闭后不再因等不到 .strm 判疑似，已有的观察条目结清为已同步；
                本地仍检查 .strm 是否存在（供「确认后清理源文件」和重传结果确认使用）
              </div>
            </div>
            <v-switch v-model="config.strm_check_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>
          <div v-if="config.strm_check_enabled" class="setting-row setting-row-stacked row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">.strm 生成方式</div>
              <div class="text-caption text-medium-emphasis">
                决定「谁来生成 .strm」：选外部工具时由你指定的外部工具负责生成，本插件只检查结果，不检测也不命令 P115StrmHelper
              </div>
            </div>
            <v-select
              v-model="config.strm_generator"
              :items="[
                { title: 'P115StrmHelper（支持一键补生成）', value: 'p115' },
                { title: '外部工具（如 LitePan）', value: 'external' },
              ]"
              variant="outlined"
              density="compact"
              class="mt-2 max-field"
              hide-details
            ></v-select>
            <div v-if="config.strm_generator === 'external'" class="text-caption text-success mt-1">
              已选外部工具生成：.strm 出现后自动解除观察，不显示「助手未运行」告警，也不显示「先尝试生成 strm」按钮。
            </div>
            <div v-else class="text-caption text-medium-emphasis mt-1">
              已选 P115StrmHelper：支持看板「先尝试生成 strm」补生成与助手未运行提醒（需助手已安装并启用）。
            </div>
          </div>
          <div class="setting-row setting-row-stacked row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">观察宽限期（分钟）</div>
              <div class="text-caption text-medium-emphasis">
                同步成功后先等多久再判定「缺 strm 就是异常」。设得比实际上传耗时短会误报，
                <b>比它长则真异常要多等一会才报</b>。大文件多时适当调大（如 30~60）。
              </div>
            </div>
            <v-text-field
              v-model.number="config.strm_grace_minutes"
              type="number"
              step="1"
              min="1"
              variant="outlined"
              density="compact"
              class="mt-2 max-field"
              hide-details
            ></v-text-field>
          </div>
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">上传中文件不判疑似（查询 CD2 队列）</div>
              <div class="text-caption text-medium-emphasis">
                判定「疑似上传异常」前，先问 CD2 这个文件是否<b>正在上传</b>。
                开着上传的不报警、也拒绝被「删旧重传」删除 ——
                否则大文件传不完（宽限期默认 5 分钟，而 8 GB 要传几十分钟）
                会被反复判疑似并删掉重传，每次作废已传的部分。
                <br>
                <b>需要在 CD2 网页「API Tokens」页生成一个 Token</b>。
                查不到时一律按原有判据处理，不影响同步。
              </div>
            </div>
            <v-switch v-model="config.cd2_query_enabled" color="primary" inset hide-details density="compact"></v-switch>
          </div>
          <div v-if="config.cd2_query_enabled" class="setting-row setting-row-stacked row-pad-x py-3 border-b">
            <div>
              <div class="font-weight-bold text-body-2">CD2 API 地址与 Token</div>
              <div class="text-caption text-medium-emphasis">
                地址填<b>从 MoviePilot 容器能访问到的</b> CD2 端口，通常是宿主机 IP 加端口
                （如 <code class="wrap-anywhere">http://192.168.1.8:19798</code>）。
                填 <code class="wrap-anywhere">127.0.0.1</code> 一般不行 —— CD2 不在本容器的回环里。
              </div>
            </div>
            <v-row density="compact" class="mt-2">
              <v-col cols="12" sm="6">
                <div class="stacked-label text-caption text-medium-emphasis">CD2 API 地址</div>
                <v-text-field
                  v-model="config.cd2_api_url"
                  placeholder="http://192.168.1.8:19798"
                  variant="outlined"
                  density="compact"
                  hide-details
                ></v-text-field>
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
            <div v-if="config.cd2_api_token_set && !config.cd2_api_token"
                 class="text-caption text-success mt-1">
              已保存 Token（出于安全不回显）。留空保存＝保持不变；如需清除请填入一个空格再删掉后保存。
            </div>
          </div>
          <div class="setting-row setting-row-inline d-flex align-center justify-space-between row-pad-x py-3">
            <div>
              <div class="font-weight-bold text-body-2">当前状态</div>
              <div class="text-caption text-medium-emphasis">
                处于观察期的文件数会在看板顶部提示，疑似异常清单在独立的「strm 疑似异常」标签页内。
              </div>
            </div>
            <v-chip size="small" variant="tonal" color="warning">
              {{ config.sync_pairs.filter((p) => (p.strm_dir || '').trim()).length }} / {{ config.sync_pairs.length }} 个映射已配置
            </v-chip>
          </div>
        </div>

        <!-- 高级调优卡：催办节奏属于"用了一段时间之后才想调"的参数，
             新用户不需要在首屏做这个决定。 -->
        <div class="settings-group-card radius-lg overflow-hidden mt-4" v-show="showAdvanced">
          <div class="setting-row setting-row-stacked row-pad-x py-3">
            <div>
              <div class="font-weight-bold text-body-2">未解决疑似异常催办提醒</div>
              <div class="text-caption text-medium-emphasis">
                当存在未解决的疑似上传异常时，定期在指定时段重新推送通知提醒（带快捷操作按钮），避免通知被新消息顶掉后遗忘。
                填 0 表示仅在首次发现时提醒一次；默认每 2 小时提醒一次。
              </div>
            </div>
            <!-- ⚠️ 三个字段都必须用框外 `.stacked-label`，**不得**传 label= ——
                 Vuetify 会因此渲染框内 label 与边框缺口，而隐藏它已失败三次
                 （见本文件 .stacked-label 那段长注释）。 -->
            <v-row density="compact" class="mt-2">
              <v-col cols="12" sm="4">
                <div class="stacked-label text-caption text-medium-emphasis">提醒间隔（小时）</div>
                <v-text-field
                  v-model.number="config.strm_suspect_remind_hours"
                  type="number"
                  step="1"
                  min="0"
                  variant="outlined"
                  density="compact"
                  hide-details
                ></v-text-field>
              </v-col>
              <v-col cols="12" sm="4">
                <div class="stacked-label text-caption text-medium-emphasis">起始时段（点）</div>
                <v-text-field
                  v-model.number="config.strm_suspect_remind_start_hour"
                  type="number"
                  step="1"
                  min="0"
                  max="23"
                  variant="outlined"
                  density="compact"
                  hide-details
                ></v-text-field>
              </v-col>
              <v-col cols="12" sm="4">
                <div class="stacked-label text-caption text-medium-emphasis">结束时段（点）</div>
                <v-text-field
                  v-model.number="config.strm_suspect_remind_end_hour"
                  type="number"
                  step="1"
                  min="0"
                  max="23"
                  variant="outlined"
                  density="compact"
                  hide-details
                ></v-text-field>
              </v-col>
            </v-row>
            <!-- 实时预览拆成两行：整句里含有 `12:00` 这类不可断串，
                 一次性排在一行会被布局门禁判红（也确实会在窄屏撑宽卡片）。 -->
            <div class="text-caption text-primary mt-1">
              <template v-if="config.strm_suspect_remind_hours > 0">
                当前设置：每天 <code class="wrap-anywhere">{{ config.strm_suspect_remind_start_hour }}:00</code>
                至 <code class="wrap-anywhere">{{ config.strm_suspect_remind_end_hour }}:00</code>，
                每 {{ config.strm_suspect_remind_hours }} 小时催办一次（其余时间免打扰）
              </template>
              <template v-else>当前设置：已禁用定期催办提醒（仅首次发现时通知一次）</template>
            </div>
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
        <v-btn variant="flat" color="primary" radius-sm class="px-6" @click="saveConfig" :loading="saving">
          <v-icon start size="16">mdi-content-save</v-icon>
          保存配置
        </v-btn>
      </v-card-actions>
    </v-card>
  </div>
</template>

<script setup>
import CollapsibleNote from './CollapsibleNote.vue'
import { ref, computed, watch, onMounted } from 'vue'

const props = defineProps({
  model: { type: Object, default: () => ({}) },
  api: { type: Object, required: true },
})

const emit = defineEmits(['close', 'switch'])

const saving = ref(false)
const error = ref(null)
const successMessage = ref(null)

// 高级设置总开关：默认关闭。新用户首屏只看到「总开关 + 两个入库开关 + 通知
// + 目录映射 + 冷却时长 + strm 核心项」，其余全部收起。
//
// ⚠️ **持久化到 localStorage**（此前注释写的是"刻意不持久化"，那个判断是错的）：
// 它虽然不是后端配置项，但描述的是**这个人的阅读习惯** —— 会用高级参数的人
// 每次打开配置页都要重新展开一遍，而这个页面字段多、展开后才能用 Ctrl+F 的
// 内容也多。它属于「per-viewer 的便利性状态」，正是 localStorage 的用途。
//
// 读写全部包 try/catch：隐私模式、站点数据被清、被其它策略禁用时，读写都会抛，
// 而这里抛异常的后果是**整个配置页打不开** —— 为一个开关付出的代价太大。
const ADV_KEY = 'rsync115sync.showAdvanced'
function _readAdvanced() {
  try {
    return localStorage.getItem(ADV_KEY) === '1'
  } catch (_e) {
    return false
  }
}
const showAdvanced = ref(_readAdvanced())
watch(showAdvanced, (v) => {
  try {
    localStorage.setItem(ADV_KEY, v ? '1' : '0')
  } catch (_e) {
    /* 存不下就算了，不影响页面功能 */
  }
})


const config = ref({
  enabled: false,
  listen_transfer: true,
  // 与后端 `SOURCE_SCAN_ENABLED_DEFAULT`（constants.py）保持一致：**默认开启**。
  // 此前这条注释写的是已废弃的 `_MISSED_SCAN_ENABLED_DEFAULT` 并称"默认关闭" ——
  // 名字和结论都不对，照它排查的人会先判错一个前提。（v0.6.0 校正）
  // 源端扫描是入库发现的主通道（2026-09-25 起取代宿主整理事件订阅）。
  source_scan_enabled: true,
  // cron 表达式（与「定时检查」同一套写法）。旧版这里是「间隔秒数」，
  // 后端会把它换算成等价的 */N 表达式并保留，见 _read_source_scan_cron。
  source_scan_cron: '*/30 * * * *',
  notify: true,
  // 4h：源端扫描引入后，冷却期多了一层职责 —— 等文件写完（见上面的 hint）
  delay_hours: 4.0,
  cron: '0 */2 * * *',
  sync_pairs: [],
  // ⚠️ 必须与后端 constants.DEFAULT_MEDIA_EXTENSIONS **逐字一致**。
  // 这是同一份默认串的第 3 份拷贝（另两份在后端默认值与旧默认值迁移表），
  // 漏改这里会让「新装用户在表单里看到的值」与「后端实际生效的值」不同 ——
  // 用户点一次保存就会把窄白名单写回去，表现为「升级后音频又不传了」。
  // Keep byte-identical with the backend default (see DEVELOPMENT §4.0f).
  media_extensions: 'mp4,mkv,ts,iso,rmvb,avi,mov,mpeg,mpg,wmv,3gp,asf,m4v,flv,m2ts,tp,f4v,srt,ssa,ass,sup,sub,idx,vtt,mp3,flac,m4a,aac,opus,wav,mka,ape,wma',
  exclude_patterns: '@eaDir/\n#recycle/\n@__thumb/\n.DS_Store\n..*',
  // 与后端 constants.DEFAULT_SIDECAR_COPY_EXTENSIONS 保持一致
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
  // 上传失败自动重试预算（v0.8.1）：默认关闭 + 上限 3，与后端 constants 一致。
  // 必须在这里写同一份默认值 —— v-model 绑 undefined 会让开关显示为关闭、
  // 上限输入框空白写回 NaN（本文件已有同类教训）。
  auto_retry_enabled: false,
  auto_retry_limit: 3,
  // ---- webhook（第二入库来源）----
  // **没有任何配置项**：入口只认 `source=rsync115sync`，其它来源归平台解析器。
  // （渠道白名单与自建端点的四条防护均已移除，见 __init__.py 的 webhook 配置节。）
  // strm 观察宽限期：与后端 DEFAULT 及 _api_get_config 的兜底值保持 6.0 一致。
  // 这里必须显式声明：/config 未返回该字段时（例如宿主配置里从未存过），
  // v-model.number 绑定 undefined 会让输入框空白并写回 NaN。
  // strm 交叉验证总开关：后端 _api_get_config 会返回该字段，但若宿主配置里
  // 从未存过、或返回体缺字段，v-model 绑定 undefined 会让开关显示为关闭 ——
  // 而实际默认是开启的。显式声明默认值，保持界面与后端一致。
  strm_check_enabled: true,
  strm_generator: 'p115',
  strm_grace_minutes: 5,
  strm_suspect_remind_hours: 2,
  strm_suspect_remind_start_hour: 9,
  strm_suspect_remind_end_hour: 21,
  // CD2 上传队列查询：默认关闭（后端 _CD2_QUERY_ENABLED_DEFAULT 也是 False）。
  // **必须在这里写同一份默认值** —— v-model 绑 undefined 会让开关显示为关闭，
  // 而若后端默认是开启，界面就会与真实状态不一致（本文件已有同类教训）。
  // ⚠️ `cd2_api_token` 初始为空串：后端**不回显**已保存的 token，
  // 只回 `cd2_api_token_set` 布尔量。留空保存＝保持不变（后端按"键存在但为空"
  // 判为清除，因此保存前不能把空串塞进 payload —— 见 saveConfig 的处理）。
  cd2_query_enabled: false,
  cd2_api_url: '',
  cd2_api_token: '',
  cd2_api_token_set: false,
})
// 当前显示的映射（Tab / 左右滑动切换），仅内存态：刷新后回到第 1 个
const activePairIndex = ref(0)

// ---- 限流参数的实时可读化：把秒数/个数换算成用户能判断的速率与提示 ----

// 窗口时长的可读表述（秒 → 分钟/小时）
const windowHumanText = computed(() => {
  const s = Number(config.value.upload_window_secs) || 0
  if (s <= 0) return '（未设置）'
  if (s % 3600 === 0) return `${s / 3600} 小时`
  if (s % 60 === 0) return `${s / 60} 分钟`
  return `${s} 秒`
})

// 平均速率：每窗口配额 / 窗口时长，让用户直观看到“每分钟大概传几个”
const effectiveRateText = computed(() => {
  const n = Number(config.value.upload_max_per_window) || 0
  const s = Number(config.value.upload_window_secs) || 0
  if (n <= 0 || s <= 0) return '未启用'
  const perMin = (n * 60) / s
  if (perMin >= 10) return `${perMin.toFixed(0)} 个/分钟`
  if (perMin >= 1) return `${perMin.toFixed(1)} 个/分钟`
  return `${(perMin * 60).toFixed(0)} 个/小时`
})

// 参数合理性提醒：避免用户把限流调成“形同虚设”或“永远跑不完”
const rateConfigWarnings = computed(() => {
  const warns = []
  const batch = Number(config.value.upload_batch_size) || 0
  const quota = Number(config.value.upload_max_per_window) || 0
  const win = Number(config.value.upload_window_secs) || 0
  const backoff = Number(config.value.backoff_secs) || 0

  if (quota <= 0) {
    warns.push('单窗口配额为 0：限流将拦截全部上传，建议保持 500 或更高。')
  }
  if (batch <= 0) {
    warns.push('单批上限为 0：单次将不处理任何文件。')
  }
  if (batch > 0 && quota > 0 && batch > quota) {
    warns.push(
      `单批上限（${batch}）大于窗口配额（${quota}）：单批就会耗尽整个窗口额度，` +
      `建议把单批上限设为不高于窗口配额。`
    )
  }
  if (win <= 0) {
    warns.push('窗口时长需大于 0 秒，否则配额会立即失效。')
  }
  if (backoff > 0 && backoff < 60) {
    warns.push(`退避时长仅 ${backoff} 秒：过短可能来不及让 115 侧恢复，建议至少 300 秒。`)
  }
  // 速率过高告警：这是最容易触发风控的配置，必须显式提示
  if (quota > 0 && win > 0) {
    const perMin = (quota * 60) / win
    if (perMin > 60) {
      warns.push(
        `当前速率约 ${perMin.toFixed(0)} 个/分钟（超过每秒 1 个），触发 115 风控的风险很高。` +
        `建议降低「单窗口上传文件数上限」或延长「限流窗口时长」。`
      )
    }
  }
  return warns
})

// 目录映射新增与限流换算无关，以下是原有逻辑

// Tab 名称优先使用「任务备注名称」，留空时回退到序号占位
function pairTabLabel(pair, idx) {
  const name = String((pair && pair.name) || '').trim()
  return name || `映射任务 #${idx + 1}`
}

function addPair() {
  config.value.sync_pairs.push({
    name: '',
    src: '',
    dest: '',
    strm_dir: '',
    // 115 网盘侧的目录，供「先尝试生成 strm」拼参数用；与 strm_dir 是两棵独立的树
    pan_dir: '',
    all_ext: false,
    cleanup_source: false,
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
  // ⚠️ 未保存就关闭会**静默丢掉全部改动**，而本页字段有几十个 ——
  // 尤其「目录映射」整块可能是用户一行行填进去的。
  // 判据用「与最近一次成功保存/加载的快照比对」而不是逐字段 watch：
  // 逐个 watch 会漏掉数组内新增元素、且要在每个字段上加一遍，迟早漂移。
  // 快照比较一把梭，新增字段自动覆盖。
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

// 注：这里曾有一段「分钟 ↔ 秒」的单位换算（源端扫描间隔）。改为 cron 表达式后
// 不再需要 —— 前后端存的是同一个字符串，没有单位可错。
// 教训值得留着：那次换算的边界处理错一次就会表现成「保存 10 分钟、回来变成 0」，
// 而 0 和 10 在界面上都"像那么回事"。**能用一个自描述的类型就别用数值 + 单位换算。**
async function loadConfig() {
  try {
    const res = await props.api.get('plugin/Rsync115Sync/config')
    if (res && res.success && res.data) {
      Object.assign(config.value, res.data)
      _snapshot = _serializeForDirty()
    }
  } catch (e) {
    console.error('读取配置失败:', e)
  }
}

// ---- 未保存改动检测 ----
//
// ⚠️ 快照只覆盖**后端真正保存的字段**，用 `_payloadForBackend()` 的同一套规整：
//   · `__uid` 是浏览器端的临时键，加一个映射就变，不能算改动；
//   · `cd2_api_token_set` / `cd2_last_error` 是后端**回显**的只读状态；
//   · 空 token 在保存时会被删键（见 _payloadForBackend 的三态处理）。
// 直接对 config 做 JSON 比较会因为这些字段出现"从没改过也被判定有改动"。
let _snapshot = ''

function _serializeForDirty() {
  try {
    const payload = _payloadForBackend()
    // 只读回显字段不参与比较
    delete payload.cd2_api_token_set
    delete payload.cd2_last_error
    // token 输入框本身也不该算改动：它是密码框，后端不回显，
    // 用户没动过时它一定是空串；保存后会立刻清空重建。
    delete payload.cd2_api_token
    return JSON.stringify(payload)
  } catch (_e) {
    // 序列化失败时保守判定为「无改动」：宁可漏一次提醒，
    // 也不要让关闭按钮变成永远弹框。
    return _snapshot
  }
}

function _isDirty() {
  return _snapshot !== '' && _serializeForDirty() !== _snapshot
}

// 去掉只属于浏览器 UI 的临时键，使 POST 出去的 sync_pairs 与后端存储结构一致。
// 用深拷贝而不是就地 delete：就地改会污染表单自身，后续再切回该映射时 __uid 就没了。
function _payloadForBackend() {
  const payload = JSON.parse(JSON.stringify(config.value))
  for (const p of payload.sync_pairs || []) {
    delete p.__uid
  }
  // ⚠️ CD2 token 的三态语义必须在**这里**落实，不能让空串原样发出去。
  //
  // 后端约定：键缺失 = 保持原值；空串 = 清除；非空 = 覆盖。
  // 而界面上的输入框在"已配置"状态下本来就是空的（后端不回显 token），
  // 所以「留空」在用户看来是"别动它"，在后端看来却是"清空"。
  // 直接发空串会让用户每保存一次配置就静默丢掉一次 token。
  // An empty field means "leave it alone" to the user but "clear" to the backend,
  // so the key is dropped entirely when a token is already stored.
  if (!payload.cd2_api_token) {
    if (payload.cd2_api_token_set) {
      delete payload.cd2_api_token
    } else {
      // 从未配置过且没填 —— 明确发空串，语义是"没有 token"
      payload.cd2_api_token = ''
    }
  }
  // 这两个是后端**回显**的只读状态，不是配置项，别回传。
  delete payload.cd2_api_token_set
  delete payload.cd2_last_error
  return payload
}

async function saveConfig() {
  saving.value = true
  error.value = null
  successMessage.value = null
  try {
    const res = await props.api.post('plugin/Rsync115Sync/config', _payloadForBackend())
    if (res && res.success) {
      successMessage.value = '配置已成功保存！'
      // 保存后立刻清掉输入框里的 token 并刷新状态：
      //  · 明文 token 没有理由继续留在表单/内存里（它已经进后端了）；
      //  · `cd2_api_token_set` 需要重新读取才能把占位提示切成"已配置"。
      // Clearing the field also prevents a later unrelated save from re-sending it.
      config.value.cd2_api_token = ''
      await loadConfig()
      // loadConfig 内部会刷新 _snapshot；这里不必再显式赋值。
      // （若 loadConfig 失败，_snapshot 保持旧值 —— 结果只是"关页面时多问一句"，
      //  比反过来的"该问却没问"安全。）
    } else {
      error.value = res?.message || '保存配置失败'
    }
  } catch (e) {
    error.value = e.message || '保存配置失败'
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  loadConfig()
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
</style>
