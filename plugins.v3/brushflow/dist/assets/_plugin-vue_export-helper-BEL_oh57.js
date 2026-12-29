const taskDefaults = {
  id: '',
  name: '',
  enabled: true,
  notify: true,
  site_id: null,
  downloader: '',
  brush_interval: 10,
  check_interval: 5,
  cron: null,
  active_time_range: null,
  site_ratio_control: false,
  site_ratio_target: null,
  disksize: null,
  maxupspeed: null,
  maxdlspeed: null,
  maxdlcount: null,
  freeleech: 'free',
  hr: 'yes',
  include: null,
  exclude: null,
  size: null,
  seeder: null,
  timezone_offset: 0,
  pubtime: null,
  seed_time: null,
  hr_seed_time: null,
  seed_ratio: null,
  seed_size: null,
  download_time: null,
  seed_avgspeed: null,
  seed_inactivetime: null,
  delete_size_range: null,
  up_speed: null,
  dl_speed: null,
  auto_archive_days: null,
  save_path: null,
  delete_except_tags: null,
  except_subscribe: true,
  proxy_delete: false,
  // 删除方式作用域：task=本任务阈值 / global=全局阈值 / downloader=下载器阈值
  dynamic_delete_scope: 'task',
  del_no_free: false,
  qb_category: null,
  strict_admission: false,
  min_free_minutes: null,
  non_hr_label: null,
  qb_auto_tmm: false,
  site_hr_active: false,
  site_skip_tips: false,
  rss_support: false,
  renew_support: false,
  free_remain_min: null,
  free_remain_max: null,
  tag: null,
};

/** 统一提取宿主 API 客户端与标准响应模型中的业务数据。 */
function unwrapResponse(response) {
  if (response && Object.prototype.hasOwnProperty.call(response, 'success')) {
    if (response.success === false) throw new Error(response.message || '操作失败')
    return response.data
  }
  return response?.data ?? response
}

/** 基于完整默认值创建可安全编辑的任务深拷贝。 */
function cloneTask(task = {}) {
  return JSON.parse(JSON.stringify({ ...taskDefaults, ...(task || {}) }))
}

/** 把表单空值和数字字段标准化为后端请求模型需要的类型。 */
function normalizeTask(task) {
  const result = cloneTask(task);
  const nullableNumbers = [
    'disksize',
    'maxupspeed',
    'maxdlspeed',
    'maxdlcount',
    'site_ratio_target',
    'seed_time',
    'min_free_minutes',
    'hr_seed_time',
    'seed_ratio',
    'seed_size',
    'download_time',
    'seed_avgspeed',
    'seed_inactivetime',
    'up_speed',
    'dl_speed',
    'auto_archive_days',
    'free_remain_min',
    'free_remain_max',
  ];
  const optionalText = [
    'cron',
    'active_time_range',
    'include',
    'exclude',
    'size',
    'seeder',
    'pubtime',
    'delete_size_range',
    'save_path',
    'delete_except_tags',
    'qb_category',
    'tag',
  ];
  nullableNumbers.forEach(key => {
    const value = result[key] === '' || result[key] === null ? null : Number(result[key]);
    result[key] = value === 0 ? null : value;
  });
  optionalText.forEach(key => {
    result[key] = String(result[key] || '').trim() || null;
  });
  const scopes = ['task', 'global', 'downloader'];
  result.dynamic_delete_scope = scopes.includes(result.dynamic_delete_scope)
    ? result.dynamic_delete_scope
    : 'task';
  result.site_id = Number(result.site_id);
  result.brush_interval = Number(result.brush_interval || 10);
  result.check_interval = Number(result.check_interval || 5);
  result.timezone_offset = Number(result.timezone_offset || 0);
  return result
}

/** 把全局设置中的空值、零值和正数标准化为后端请求类型。 */
/** 单个下载器的空限额草稿。 */
function emptyDownloaderLimit() {
  return { disksize: null, proxy_delete: false, delete_size_range: null }
}

/** 深拷贝下载器限额，避免直接改到 status 里的原始对象。 */
function cloneDownloaderLimits(limits = {}) {
  const source = limits && typeof limits === 'object' ? limits : {};
  const result = {};
  Object.entries(source).forEach(([name, value]) => {
    result[name] = { ...emptyDownloaderLimit(), ...(value || {}) };
  });
  return result
}

function normalizeSettings(settings = {}) {
  const result = { ...(settings || {}) };
  const limitFields = ['global_disksize', 'global_maxdlcount', 'global_maxupspeed', 'global_maxdlspeed'];
  limitFields.forEach(key => {
    const value = Number(result[key] || 0);
    result[key] = value > 0 ? value : null;
  });
  result.global_proxy_delete = Boolean(result.global_proxy_delete);
  result.global_delete_size_range = result.global_proxy_delete
    ? String(result.global_delete_size_range || '').trim() || null
    : null;
  // 下载器级限额：空项不下发，避免后端存下无意义的空壳；关闭动态删种时清掉阈值
  const limits = {};
  Object.entries(cloneDownloaderLimits(result.downloader_limits)).forEach(([name, item]) => {
    const disksize = Number(item.disksize || 0);
    const proxyDelete = Boolean(item.proxy_delete);
    const sizeRange = proxyDelete ? String(item.delete_size_range || '').trim() || null : null;
    if (!(disksize > 0) && !proxyDelete && !sizeRange) return
    limits[name] = {
      disksize: disksize > 0 ? disksize : null,
      proxy_delete: proxyDelete,
      delete_size_range: sizeRange,
    };
  });
  result.downloader_limits = limits;
  return result
}

/** 将字节数格式化为适合紧凑界面展示的容量文本。 */
function formatBytes(value) {
  const bytes = Number(value || 0);
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const number = bytes / 1024 ** index;
  return `${number >= 100 ? number.toFixed(0) : number.toFixed(1)} ${units[index]}`
}

/** 将时间值格式化为当前界面使用的月日与时分。 */
function formatDateTime(value) {
  if (!value) return '暂无'
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value)
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

/** 计算一次运行记录的秒级耗时。 */
function formatDuration(startedAt, finishedAt) {
  if (!startedAt || !finishedAt) return '-'
  const seconds = Math.max(Math.round((new Date(finishedAt) - new Date(startedAt)) / 1000), 0);
  return `${seconds} 秒`
}

/** 返回任务状态对应的中文文本、主题色和图标。 */
function taskStateMeta(state) {
  const states = {
    running: { text: '运行中', color: 'success', icon: 'mdi-check-circle-outline' },
    brush: { text: '正在刷新', color: 'primary', icon: 'mdi-sync' },
    check: { text: '正在检查', color: 'info', icon: 'mdi-progress-check' },
    paused: { text: '已暂停', color: 'secondary', icon: 'mdi-pause-circle-outline' },
    waiting: { text: '等待时段', color: 'warning', icon: 'mdi-clock-outline' },
    waiting_ratio: { text: '待刷流', color: 'warning', icon: 'mdi-target' },
    ratio_unavailable: { text: '等待数据', color: 'info', icon: 'mdi-database-clock-outline' },
    disabled: { text: '插件停用', color: 'secondary', icon: 'mdi-stop-circle-outline' },
    error: { text: '运行异常', color: 'error', icon: 'mdi-alert-circle-outline' },
  };
  return states[state] || states.running
}

/** 优先使用下载器文件完成度，旧记录兼容下载量；未完成时不舍入成做种。 */
function torrentProgress(item) {
  const size = Number(item?.size || 0);
  const progress = item?.progress != null
    ? Number(item.progress)
    : size > 0 ? Number(item?.downloaded || 0) / size : 0;
  if (!Number.isFinite(progress)) return 0
  if (progress >= 1) return 100
  return Math.max(0, Math.min(Math.round(progress * 100), 99))
}

const _export_sfc = (sfc, props) => {
  const target = sfc.__vccOpts || sfc;
  for (const [key, val] of props) {
    target[key] = val;
  }
  return target;
};

export { _export_sfc as _, formatDateTime as a, formatDuration as b, cloneTask as c, torrentProgress as d, emptyDownloaderLimit as e, formatBytes as f, cloneDownloaderLimits as g, normalizeSettings as h, normalizeTask as n, taskStateMeta as t, unwrapResponse as u };
