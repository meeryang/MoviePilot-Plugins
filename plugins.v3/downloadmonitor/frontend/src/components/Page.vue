<template>
  <div class="dm-page">
    <!-- 顶部板块切换：下载监控 / 流量分布 / 站点数据（内容居中） -->
    <div class="dm-tabs">
      <button class="dm-tab" :class="{ on: tab === 'download' }" @click="tab = 'download'">下载监控</button>
      <button class="dm-tab" :class="{ on: tab === 'traffic' }" @click="tab = 'traffic'">流量分布</button>
      <button class="dm-tab" :class="{ on: tab === 'sites' }" @click="tab = 'sites'">站点数据</button>
    </div>

    <!-- 三板块共用容器：高度统一取「流量分布」的自然高度 -->
    <div ref="pagePanelRef" class="dm-panel" @scroll="onPageScroll">

    <!-- ① 下载监控：原有内容保持不变 -->
    <div v-show="tab === 'download'">
      <!-- 顶部 -->
      <div class="dm-head">
        <div class="dm-head__copy">
          <div class="dm-head__title">下载/上传速度</div>
          <div class="dm-head__en">Download / Upload Speed</div>
        </div>
        <div class="dm-head__right">
          <div class="dm-head__speed">
            <span class="dm-head__spd dl"><b>下载</b><em>DL</em>↓ {{ fmtSpeed(chipCounts.dlspeed) }}</span>
            <span class="dm-head__spd ul"><b>上传</b><em>UL</em>↑ {{ fmtSpeed(chipCounts.upspeed) }}</span>
          </div>
          <span class="dm-head__upd">Updated {{ lastUpdated || '—' }}</span>
        </div>
        <div class="dm-flex" />
        <button class="dm-btn" :disabled="filling" @click="fillPosters">
          {{ filling ? '补全中…' : '补全封面' }}
        </button>
        <button class="dm-btn" :class="{ spin: loading }" @click="refresh(true)">
          {{ loading ? '刷新中…' : '刷新' }}
        </button>
      </div>

      <!-- 筛选栏 -->
      <div class="dm-bar">
        <div class="dm-selwrap">
          <button class="dm-sel" @click="dlOpen = !dlOpen">
            下载器：{{ selDl === 'all' ? '全部' : selDl }} ▾
          </button>
          <div v-if="dlOpen" class="dm-menu" :style="{ background: menuBg, color: menuFg }">
            <div class="dm-mi" @click="selDl = 'all'; dlOpen = false">
              <span class="dm-ln">全部下载器</span><span class="dm-lc">{{ rows.length }}</span>
            </div>
            <div v-for="d in dlItems" :key="d.name" class="dm-mi" @click="selDl = d.name; dlOpen = false">
              <span class="dm-ln">{{ d.name }}<span v-if="!d.ok" class="dm-err">· 取任务失败</span></span>
              <span class="dm-lc">{{ d.count }}</span>
            </div>
          </div>
        </div>

        <div class="dm-selwrap">
          <button class="dm-sel" @click="selOpen = !selOpen">
            标签：{{ selLabels.length ? selLabels.length + ' 项' : '全部' }} ▾
          </button>
          <div v-if="selOpen" class="dm-menu" :style="{ background: menuBg, color: menuFg }">
            <div class="dm-mi" @click="clearLabels">标签：全部</div>
            <label v-for="l in labelItems" :key="l[0]" class="dm-mi">
              <input type="checkbox" :value="l[0]" v-model="selLabels" />
              <span class="dm-ln">{{ l[0] }}</span>
              <span class="dm-lc">{{ l[1] }}</span>
            </label>
          </div>
        </div>

        <button class="dm-sort" @click="cycleSort">{{ sortText }}</button>

        <button
          v-for="c in chips"
          :key="c.k"
          class="dm-chip"
          :class="{ on: state === c.k }"
          @click="state = c.k"
        >
          {{ c.t }}<span class="dm-n">{{ c.n }}</span>
        </button>

        <input v-model="kw" class="dm-input" placeholder="搜索标题…" />
        <span class="dm-cnt">已筛选 {{ filtered.length }} / 共 {{ rows.length }} 条</span>
      </div>

      <!-- 批量操作 -->
      <div v-if="sel.size" class="dm-batch">
        已选 {{ sel.size }} 个
        <button class="dm-btn" @click="act('pause', [...sel])">暂停</button>
        <button class="dm-btn" @click="act('resume', [...sel])">开始</button>
        <button class="dm-btn danger" @click="act('delete', [...sel])">删除</button>
        <button class="dm-btn" @click="sel.clear(); selTick++">取消选择</button>
      </div>

      <!-- 卡片列表 -->
      <div class="dm-grid">
        <div v-for="r in filtered" :key="r.hash" class="dm-card" :class="{ picked: sel.has(r.hash) }">
          <div class="dm-poster" :style="posterStyle(r)">
            <span v-if="!r.poster" class="dm-ph">无封面</span>
          </div>
          <div class="dm-body">
            <div class="dm-row1">
              <span class="dm-title" :title="r.name">{{ r.name }}</span>
              <span class="dm-state" :class="'st-' + r.state">{{ r.state_text }}</span>
            </div>
            <div class="dm-tags">
              <span class="dm-tag dlr">{{ r.downloader }}</span>
              <span v-for="t in r.labels" :key="t" class="dm-tag" @click="toggleLabel(t)">{{ t }}</span>
            </div>
            <div class="dm-prog">
              <div class="dm-bar-in" :style="{ width: r.progress + '%' }" :class="{ done: r.progress >= 99.9 }" />
            </div>
            <div class="dm-meta">
              <span>{{ r.progress.toFixed(1) }}%</span>
              <span>{{ fmtSize(r.size) }}</span>
              <span v-if="r.dlspeed">↓ {{ fmtSpeed(r.dlspeed) }}</span>
              <span v-if="r.upspeed">↑ {{ fmtSpeed(r.upspeed) }}</span>
              <span>分享率 {{ r.ratio }}</span>
              <span>{{ fmtDate(r.added_on) }}</span>
            </div>
            <div class="dm-ops">
              <button class="dm-btn" @click="togglePick(r.hash)">{{ sel.has(r.hash) ? '取消' : '选择' }}</button>
              <button v-if="r.state === 'paused'" class="dm-btn" @click="act('resume', [r.hash])">开始</button>
              <button v-else class="dm-btn" @click="act('pause', [r.hash])">暂停</button>
              <button class="dm-btn danger" @click="act('delete', [r.hash])">删除</button>
            </div>
          </div>
        </div>
      </div>

      <div v-if="!filtered.length" class="dm-empty">
        {{ rows.length ? '没有符合筛选条件的任务' : '暂无任务（检查下载器是否连通）' }}
      </div>

      <div class="dm-foot">
        <span>{{ msg }}</span>
      </div>
    </div>

    <!-- ② 流量分布：复用 Dashboard 的图表区块 -->
    <SitePanel v-if="tab === 'traffic'" mode="traffic" />

    <!-- ③ 站点数据：复用 Dashboard 的明细表区块 -->
    <SitePanel v-if="tab === 'sites'" mode="sites" />
    </div><!-- /dm-panel -->
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
// 注意：不要 import 另一个 expose 组件（Dashboard.vue）。联邦构建下 Page chunk 静态 import
// 另一个 expose chunk 会在宿主加载时失败，故用同内容的普通组件 SitePanel.vue。
import SitePanel from './SitePanel.vue'

// 顶部板块：download=下载监控 / traffic=流量分布 / sites=站点数据
const TAB_STORE_KEY = 'dm_page_tab_v1'
function readTabStore(): 'download' | 'traffic' | 'sites' {
  try {
    const v = localStorage.getItem(TAB_STORE_KEY)
    return v === 'traffic' || v === 'sites' || v === 'download' ? v : 'download'
  } catch { return 'download' }
}
const tab = ref<'download' | 'traffic' | 'sites'>(readTabStore())
let tabSilent = false            // 静默测高期间不写 localStorage，避免覆盖用户选择
watch(tab, (v) => {
  if (tabSilent) return
  try { localStorage.setItem(TAB_STORE_KEY, v) } catch { /* 忽略 */ }
})
/* 三板块高度统一：以「流量分布」的自然高度为基准 */
// 滚动位置保持：刷新/重挂载后回到原位置
const PAGE_SCROLL_KEY = 'dm_page_scroll_v1'
let savedPageScroll = 0
try { savedPageScroll = Number(localStorage.getItem(PAGE_SCROLL_KEY) || 0) || 0 } catch { savedPageScroll = 0 }
function onPageScroll(e: Event) {
  savedPageScroll = (e?.target as HTMLElement)?.scrollTop || 0
  try { localStorage.setItem(PAGE_SCROLL_KEY, String(savedPageScroll)) } catch { /* 忽略 */ }
}
async function restorePageScroll() {
  await nextTick()
  if (pagePanelRef.value && savedPageScroll > 0) pagePanelRef.value.scrollTop = savedPageScroll
}

const pagePanelRef = ref<HTMLElement | null>(null)
const pagePanelH = ref(0)
function measurePagePanel() {
  const h = pagePanelRef.value?.offsetHeight || 0
  if (h > pagePanelH.value) pagePanelH.value = h
}

const API = '/api/v1/plugin/DownloadMonitor'
const selOpen = ref(false)
const dlOpen = ref(false)
const selDl = ref('all')
const selLabels = ref<string[]>([])
const state = ref('active')   // 默认打开「活动」标签
const kw = ref('')
const sort = ref<'' | 'asc' | 'desc'>('')
const rows = ref<any[]>([])
const downloaders = ref<any[]>([])
const stats = ref<any>({ all: 0, downloading: 0, seeding: 0, paused: 0, completed: 0, error: 0, dlspeed: 0, upspeed: 0 })
const loading = ref(false)
const lastUpdated = ref('')
const msg = ref('')
const sel = ref(new Set<string>())
const selTick = ref(0)
const menuBg = ref('')
const menuFg = ref('')
const filling = ref(false)
let timer: any = null

/* ---------- 采样 MP 真实背景色（glass 主题会覆盖 CSS 变量，只能实测） ---------- */
function luminance(rgb: string): number {
  const m = rgb.match(/(\d+)[,\s]+(\d+)[,\s]+(\d+)/)
  if (!m) return 255
  const [r, g, b] = [+m[1], +m[2], +m[3]]
  return 0.299 * r + 0.587 * g + 0.114 * b
}

function sampleTheme() {
  let bg = ''
  try {
    // 从页面根节点往上找第一个有实色背景的祖先
    let el: HTMLElement | null = document.querySelector('.dm-page')
    while (el) {
      const c = getComputedStyle(el).backgroundColor
      if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') { bg = c; break }
      el = el.parentElement
    }
    if (!bg) bg = getComputedStyle(document.body).backgroundColor
    if (!bg || bg === 'rgba(0, 0, 0, 0)') {
      // 兜底：按 Vuetify 主题色判断
      const probe = getComputedStyle(document.documentElement).getPropertyValue('--v-theme-surface').trim()
      bg = probe ? `rgb(${probe})` : 'rgb(255, 255, 255)'
    }
  } catch { bg = 'rgb(255, 255, 255)' }
  menuBg.value = bg
  // 深色背景给白字（与 MP 一致），浅色背景自动转深字避免看不见
  menuFg.value = luminance(bg) > 150 ? 'rgb(33, 33, 33)' : 'rgb(255, 255, 255)'
}

/* ---------- 鉴权：从 MP 前端已登录态里取 JWT ---------- */
function getToken(): string {
  try {
    // MP 把登录态存在 localStorage 的 auth 键里：{"token":"eyJ...","user":{...}}
    const auth = localStorage.getItem('auth')
    if (auth) {
      try {
        const j = JSON.parse(auth)
        if (j && typeof j.token === 'string' && j.token) return j.token
      } catch { /* ignore */ }
    }
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i) || ''
      const v = localStorage.getItem(k) || ''
      if (v.startsWith('eyJ') && v.split('.').length === 3) return v
      try {
        const j = JSON.parse(v)
        if (j && typeof j === 'object' && typeof j.token === 'string' && j.token) return j.token
      } catch { /* 非 JSON 忽略 */ }
    }
  } catch { /* ignore */ }
  const m = document.cookie.match(/(?:^|;\s*)(?:moviepilot|token|access_token)=([^;]+)/)
  return m ? decodeURIComponent(m[1]) : ''
}

async function call(path: string, params: Record<string, any> = {}, method = 'GET'): Promise<any> {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, String(v)) })
  const tok = getToken()
  // 只走 Authorization 头：apikey 参数在 MP 里只认系统 API 密钥，传 JWT 会 401
  const headers: Record<string, string> = {}
  if (tok) headers.Authorization = `Bearer ${tok}`
  const r = await fetch(`${API}${path}?${q.toString()}`, { method, headers, credentials: 'same-origin' })
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return await r.json()
}

async function refresh(force = false) {
  loading.value = true
  try {
    const d = await call('/torrents', force ? { force: 1 } : {})
    rows.value = d.rows || []
    downloaders.value = d.downloaders || []
    stats.value = d.stats || stats.value
    lastUpdated.value = new Date().toLocaleTimeString()
    msg.value = `更新于 ${lastUpdated.value}`
  } catch (e: any) {
    msg.value = `读取失败：${e?.message || e}`
  } finally {
    loading.value = false
  }
}

async function act(action: string, hashes: string[]) {
  if (!hashes.length) return
  if (action === 'delete' && !confirm(`确定删除 ${hashes.length} 个任务？（不删除文件）`)) return
  try {
    const d = await call('/action', { action, hashes: hashes.join(','), delete_files: 0 }, 'POST')
    msg.value = d.success ? `已${action === 'pause' ? '暂停' : action === 'resume' ? '开始' : '删除'} ${d.done} 个`
      : `部分失败：${(d.errors || []).join('; ')}`
    sel.value.clear()
    selTick.value++
    await refresh(true)
  } catch (e: any) {
    msg.value = `操作失败：${e?.message || e}`
  }
}

/* ---------- 补全缺失封面 ---------- */
async function fillPosters() {
  filling.value = true
  msg.value = '已提交封面补全任务，稍后自动刷新…'
  try {
    const d = await call('/fill_posters', {}, 'POST')
    const n = d.added ?? d.count ?? d.queued
    msg.value = n !== undefined ? `已入队补全封面 ${n} 个，稍后自动刷新…` : '补全任务已提交'
    setTimeout(() => { refresh(true) }, 12000)
    setTimeout(() => { refresh(true) }, 30000)
  } catch (e: any) {
    msg.value = `补全失败：${e?.message || e}`
  } finally {
    filling.value = false
  }
}

/* ---------- 筛选 / 联动 / 排序 ---------- */
// 联动基础集：下载器 + 标签 + 关键词
const base = computed(() => {
  const k = kw.value.trim().toLowerCase()
  return rows.value.filter(r => {
    if (selDl.value !== 'all' && r.downloader !== selDl.value) return false
    if (selLabels.value.length && !selLabels.value.some(l => (r.labels || []).includes(l))) return false
    if (k && !String(r.name).toLowerCase().includes(k)) return false
    return true
  })
})

// 状态计数随「下载器 + 标签」联动
const chipCounts = computed(() => {
  const c: Record<string, number> = { all: 0, active: 0, downloading: 0, seeding: 0,
    paused: 0, completed: 0, error: 0 }
  const speed = { dlspeed: 0, upspeed: 0 }
  base.value.forEach(r => {
    c.all++
    if (c[r.state] !== undefined) c[r.state]++
    // 「活动」= 当前有下载或上传流量
    if ((r.dlspeed || 0) > 0 || (r.upspeed || 0) > 0) c.active++
    speed.dlspeed += r.dlspeed || 0
    speed.upspeed += r.upspeed || 0
  })
  return { ...c, ...speed }
})

const chips = computed(() => [
  { k: 'all', t: '全部', n: chipCounts.value.all },
  { k: 'active', t: '活动', n: chipCounts.value.active },
  { k: 'downloading', t: '下载中', n: chipCounts.value.downloading },
  { k: 'seeding', t: '做种', n: chipCounts.value.seeding },
  { k: 'paused', t: '已暂停', n: chipCounts.value.paused },
  { k: 'completed', t: '已完成', n: chipCounts.value.completed },
  { k: 'error', t: '错误', n: chipCounts.value.error },
])

const sortText = computed(() => (sort.value === 'asc' ? '按日期排序 ↑' : sort.value === 'desc' ? '按日期排序 ↓' : '按日期排序 ↕'))

function cycleSort() {
  sort.value = sort.value === '' ? 'asc' : sort.value === 'asc' ? 'desc' : ''
}

// 下载器下拉：以后端配置的下载器为准（即使某路取任务失败也照样列出）
const dlItems = computed(() => {
  const cnt: Record<string, number> = {}
  rows.value.forEach(r => { cnt[r.downloader] = (cnt[r.downloader] || 0) + 1 })
  if (downloaders.value.length) {
    return downloaders.value.map((d: any) => ({
      name: d.name, count: cnt[d.name] || 0, ok: d.ok !== false, error: d.error || '',
    }))
  }
  return Object.keys(cnt).map(n => ({ name: n, count: cnt[n], ok: true, error: '' }))
})

// 标签下拉：跟着「下载器」联动，只显示该下载器下存在的标签与数量
const labelItems = computed(() => {
  const m: Record<string, number> = {}
  rows.value.forEach(r => {
    if (selDl.value !== 'all' && r.downloader !== selDl.value) return
    ;(r.labels || []).forEach(l => { m[l] = (m[l] || 0) + 1 })
  })
  return Object.entries(m).sort((a, b) => b[1] - a[1])
})

const filtered = computed(() => {
  selTick.value
  let list = base.value
  if (state.value === 'active') {
    list = list.filter(r => (r.dlspeed || 0) > 0 || (r.upspeed || 0) > 0)
  } else if (state.value !== 'all') {
    list = list.filter(r => r.state === state.value)
  }
  if (sort.value === 'asc') list = [...list].sort((a, b) => (a.added_on || 0) - (b.added_on || 0))
  if (sort.value === 'desc') list = [...list].sort((a, b) => (b.added_on || 0) - (a.added_on || 0))
  return list
})

function toggleLabel(t: string) {
  const i = selLabels.value.indexOf(t)
  if (i >= 0) selLabels.value.splice(i, 1)
  else selLabels.value.push(t)
}
function clearLabels() { selLabels.value = []; selOpen.value = false }
function togglePick(h: string) {
  if (sel.value.has(h)) sel.value.delete(h)
  else sel.value.add(h)
  selTick.value++
}

/* ---------- 格式化 ---------- */
function fmtSize(n: number) {
  if (!n) return '0 B'
  const u = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0
  let v = n
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(v >= 100 ? 0 : 1)} ${u[i]}`
}
function fmtSpeed(n: number) { return n ? `${fmtSize(n)}/s` : '0 B/s' }
function fmtDate(ts: number) {
  if (!ts) return '—'
  const d = new Date(ts * 1000)
  const p = (x: number) => String(x).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}
function posterStyle(r: any) {
  return r.poster ? { backgroundImage: `url("${r.poster}")` } : {}
}

onMounted(() => {
  restorePageScroll()
  sampleTheme()
  refresh(true)
  // 静默量一次「流量分布」高度，作为三板块统一高度（同轮渲染内切回，肉眼不可见）
  setTimeout(async () => {
    const prev = tab.value
    tabSilent = true
    tab.value = 'traffic'
    await nextTick()
    measurePagePanel()
    tab.value = prev
    await nextTick()
    tabSilent = false
    if (typeof ResizeObserver !== 'undefined' && pagePanelRef.value) {
      new ResizeObserver(() => measurePagePanel()).observe(pagePanelRef.value)
    }
  }, 900)
  timer = setInterval(() => { sampleTheme(); if (!document.hidden) refresh() }, 5000)
})
// 每次切到流量分布后再量一次（数据异步加载完高度才稳定）
watch(tab, async (v) => {
  if (v !== 'traffic') return
  await nextTick()
  setTimeout(measurePagePanel, 1500)
  setTimeout(measurePagePanel, 3000)
})
onBeforeUnmount(() => { if (timer) clearInterval(timer) })
watch(state, () => { selTick.value++ })
</script>

<style scoped>
.dm-page { padding: 8px 4px 24px; color: inherit; }
/* 头部：与「已完成的下载任务监控」保持一致（标题+英文 / 网速 / 刷新时间） */
.dm-head {
  display: flex; align-items: flex-start; gap: 12px; flex-wrap: wrap;
  margin-block: 6px; padding-block: 6px;
  border-block-start: 1px solid rgba(var(--v-theme-on-surface), .12);
  border-block-end: 1px solid rgba(var(--v-theme-on-surface), .12);
}
.dm-head__copy { min-width: 0; }
.dm-head__title { font-size: .95rem; font-weight: 700; line-height: 1.3; }
.dm-head__en { margin-top: 2px; font-size: .72rem; color: rgba(var(--v-theme-on-surface), .6); font-variant-numeric: tabular-nums; }
.dm-head__right { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; flex: 0 0 auto; }
.dm-head__speed { display: flex; align-items: center; gap: 12px; height: calc(.95rem * 1.3); }
.dm-head__spd { display: inline-flex; align-items: center; gap: 4px; font-size: .8rem; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; line-height: 1; }
.dm-head__spd b { font-size: .78rem; font-weight: 700; }
.dm-head__spd em { font-style: normal; font-size: .6rem; font-weight: 700; letter-spacing: .5px; opacity: .55; }
.dm-head__spd.dl { color: #10b981; }
.dm-head__spd.ul { color: #3b82f6; }
.dm-head__upd { font-size: .72rem; color: rgba(var(--v-theme-on-surface), .6); font-variant-numeric: tabular-nums; white-space: nowrap; }
.dm-flex { flex: 1; }

.dm-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.dm-selwrap { position: relative; }
.dm-sel, .dm-sort, .dm-chip, .dm-btn {
  font: inherit; font-size: 13px; line-height: 1; padding: 7px 11px; height: 32px;
  border-radius: 15px; cursor: pointer; color: inherit;
  border: 1px solid color-mix(in srgb, currentColor 28%, transparent);
  background: color-mix(in srgb, currentColor 6%, transparent);
  transition: background .15s, border-color .15s;
}
.dm-sel { border-radius: 6px; }
.dm-sort { border-radius: 6px; }
.dm-chip .dm-n { margin-left: 6px; opacity: .6; font-size: 11px; }
.dm-chip.on { background: #8d51f9; border-color: #8d51f9; color: #fff; }
.dm-chip.on .dm-n { opacity: .9; }
.dm-input {
  height: 32px; padding: 0 12px; border-radius: 6px; color: inherit; font: inherit; font-size: 13px;
  border: 1px solid color-mix(in srgb, currentColor 28%, transparent);
  background: color-mix(in srgb, currentColor 6%, transparent); min-width: 160px;
}
.dm-input::placeholder { color: currentColor; opacity: .45; }
.dm-cnt { font-size: 12px; opacity: .65; margin-left: auto; }

.dm-menu {
  position: absolute; z-index: 30; top: 36px; left: 0; min-width: 240px; max-height: 340px; overflow: auto;
  border-radius: 8px; padding: 6px; box-shadow: 0 10px 30px rgba(0,0,0,.45);
  border: 1px solid color-mix(in srgb, currentColor 22%, transparent);
}
.dm-mi { display: flex; align-items: center; gap: 8px; padding: 7px 9px; border-radius: 6px; font-size: 13px; cursor: pointer; }
.dm-mi:hover { background: color-mix(in srgb, currentColor 14%, transparent); }
.dm-ln { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dm-lc { opacity: .8; font-size: 11px; font-variant-numeric: tabular-nums; }
.dm-err { color: #ef4444; font-size: 11px; margin-left: 4px; }

.dm-batch { display: flex; align-items: center; gap: 8px; font-size: 13px; margin-bottom: 10px; padding: 8px 10px;
  border-radius: 8px; background: color-mix(in srgb, currentColor 6%, transparent); }
.dm-btn.danger { color: #ef4444; border-color: color-mix(in srgb, #ef4444 45%, transparent); }

/* 卡片：等高网格，避免出现长短不齐和大片空白 */
.dm-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(400px, 1fr));
  grid-auto-rows: 158px; gap: 12px; align-items: stretch; }
.dm-card { display: flex; gap: 12px; padding: 12px; border-radius: 10px; height: 100%;
  box-sizing: border-box; overflow: hidden;
  background: color-mix(in srgb, currentColor 5%, transparent);
  border: 1px solid color-mix(in srgb, currentColor 14%, transparent); }
.dm-card.picked { border-color: #8d51f9; box-shadow: 0 0 0 1px #8d51f9 inset; }
.dm-poster { width: 96px; height: 128px; flex: 0 0 96px; border-radius: 8px;
  background: color-mix(in srgb, currentColor 10%, transparent) center/cover no-repeat;
  display: flex; align-items: center; justify-content: center; }
.dm-ph { font-size: 11px; opacity: .4; }
.dm-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 5px;
  justify-content: space-between; }
.dm-row1 { display: flex; gap: 8px; align-items: baseline; min-width: 0; }
.dm-title { font-size: 13px; font-weight: 600; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; flex: 1; }
.dm-state { font-size: 11px; padding: 2px 6px; border-radius: 4px; background: color-mix(in srgb, currentColor 12%, transparent); }
.dm-state.st-downloading { color: #3b82f6; }
.dm-state.st-seeding { color: #10b981; }
.dm-state.st-paused { color: #f59e0b; }
.dm-state.st-error { color: #ef4444; }
.dm-tags { display: flex; gap: 5px; flex-wrap: nowrap; overflow: hidden; }
.dm-tag { font-size: 11px; padding: 2px 7px; border-radius: 10px; cursor: pointer; white-space: nowrap;
  background: color-mix(in srgb, currentColor 10%, transparent); }
.dm-tag.dlr { cursor: default; opacity: .7; }
.dm-prog { height: 5px; border-radius: 3px; overflow: hidden; background: color-mix(in srgb, currentColor 12%, transparent); flex: 0 0 auto; }
.dm-bar-in { height: 100%; background: #3b82f6; transition: width .4s; }
.dm-bar-in.done { background: #10b981; }
.dm-meta { display: flex; gap: 10px; flex-wrap: nowrap; overflow: hidden; font-size: 11px; opacity: .7;
  font-variant-numeric: tabular-nums; white-space: nowrap; }
.dm-ops { display: flex; gap: 6px; margin-top: 0; flex: 0 0 auto; }
.dm-ops .dm-btn { height: 26px; padding: 5px 10px; font-size: 12px; }
.dm-empty { text-align: center; opacity: .55; padding: 40px 0; font-size: 13px; }
.dm-foot { margin-top: 10px; font-size: 11px; opacity: .5; }
/* 顶部分板块 tab：整行居中 */
/* 三板块容器：内容超出在内部滚动 */
.dm-panel {
  display: flex; flex-direction: column; flex: 1 1 auto; min-block-size: 0;
  overflow-y: auto; overscroll-behavior: contain;
  scrollbar-width: thin; scrollbar-color: rgba(var(--v-theme-on-surface), .28) transparent;
  padding-right: 2px;
}

.dm-tabs { display: flex; justify-content: center; align-items: center; gap: 8px; margin: 0 0 14px; flex: 0 0 auto; }
.dm-tab {
  min-width: 108px; height: 32px; padding: 0 18px; font: inherit; font-size: 13px;
  border-radius: 8px; border: 1px solid rgba(148,163,184,.35);
  background: transparent; color: inherit; cursor: pointer; opacity: .72;
  transition: background .18s, opacity .18s, border-color .18s;
}
.dm-tab:hover { opacity: 1; border-color: rgba(var(--v-theme-primary), .45); color: rgb(var(--v-theme-primary)); }
.dm-tab.on {
  opacity: 1;
  background: rgba(var(--v-theme-primary), .16);
  border-color: rgba(var(--v-theme-primary), .5);
  color: rgb(var(--v-theme-primary));
  font-weight: 600;
}
</style>
