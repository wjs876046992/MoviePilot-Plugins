/**
 * 健康自检摘要的展示纯函数（配置页与看板共用）。
 *
 * 为什么单独成模块：这两块文本/配色逻辑在两个组件里逐字重复，
 * 任何一处改文案或配色，另一处都会悄悄分叉。单点定义后，导入即用。
 */

export function overallChipColor(overall) {
  return { ok: 'success', notice: 'warning', severe: 'error', unverified: 'info' }[overall] || 'default'
}

export function overallChipLabel(overall, counts) {
  const c = counts || {}
  if (overall === 'ok') return '环境正常，参数合理'
  if (overall === 'severe') return `发现 ${c.severe || 0} 项严重问题`
  if (overall === 'unverified') return `部分项目未核实（${c.unverified || 0} 项）`
  return `可正常使用，有 ${c.notice || 0} 项建议优化`
}

export function formatCheckedTime(ts) {
  const d = new Date(Number(ts) * 1000)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}
