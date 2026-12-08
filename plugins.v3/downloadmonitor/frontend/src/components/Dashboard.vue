<template>
  <div class="dm-dash">
    <div class="dm-dash__surface">
      <!-- 板块切换：下载监控 / 流量分布 / 站点数据（仅整页模式显示，内容居中） -->
      <div v-if="showTabs" class="dm-tabs">
        <button class="dm-tab" :class="{ on: innerTab === 'download' }" @click="innerTab = 'download'">下载监控</button>
        <button class="dm-tab" :class="{ on: innerTab === 'traffic' }" @click="innerTab = 'traffic'">流量分布</button>
        <button class="dm-tab" :class="{ on: innerTab === 'sites' }" @click="innerTab = 'sites'">站点数据</button>
        <button class="dm-tab" :class="{ on: innerTab === 'stats' }" @click="innerTab = 'stats'">数据统计</button>
      </div>

      <!-- 三板块共用容器：高度统一取「流量分布」的自然高度，切换时不跳动 -->
      <div ref="panelRef" class="dm-panel" @scroll="onPanelScroll">
      <!-- 头部：标题 + 右侧网速（原刷新按钮位置，靠右；与标题同一水平中线） -->
      <div v-if="showDown" class="dm-dash__head">
        <div class="dm-dash__head-copy">
          <div class="dm-dash__title">下载/上传速度</div>
          <div class="dm-dash__subtitle">Download / Upload Speed</div>
        </div>
        <div class="dm-dash__right">
          <div class="dm-dash__speed">
            <span class="dm-dash__spd dl"><b>下载</b><em>DL</em>↓ {{ fmtSpeed(stat.dlspeed) }}</span>
            <span class="dm-dash__spd ul"><b>上传</b><em>UL</em>↑ {{ fmtSpeed(stat.upspeed) }}</span>
          </div>
          <span class="dm-dash__updated">Updated {{ updatedAt || '—' }}</span>
        </div>
      </div>

      <!-- 失败提示：距上次成功超过 10 分钟才出现 -->
      <div v-if="showDown && showErr" class="dm-dash__notice" role="alert">
        {{ err }}<template v-if="loaded">（显示的是上次成功获取的数据）</template>
      </div>

      <!-- 统计格：一行 4 个，数字居中 -->
      <div v-if="showDown" class="dm-dash__metrics">
        <div class="dm-dash__metric">
          <div class="dm-dash__metric-label">任务总数</div>
          <div class="dm-dash__metric-value">{{ loaded ? stat.all : '—' }}</div>
        </div>
        <div class="dm-dash__metric">
          <div class="dm-dash__metric-label">下载中</div>
          <div class="dm-dash__metric-value green">{{ loaded ? stat.downloading : '—' }}</div>
        </div>
        <div class="dm-dash__metric">
          <div class="dm-dash__metric-label">做种中</div>
          <div class="dm-dash__metric-value blue">{{ loaded ? stat.seeding : '—' }}</div>
        </div>
        <div class="dm-dash__metric">
          <div class="dm-dash__metric-label">已暂停</div>
          <div class="dm-dash__metric-value grey">{{ loaded ? stat.paused : '—' }}</div>
        </div>
      </div>

      <!-- 下载器明细：固定在榜单滚动区之上 -->
      <div v-if="showDown && dlView.length" class="dm-dash__dltable">
          <div class="dm-dash__dlrow dm-dash__dlrow--head">
            <span>下载器名称</span>
            <span>任务总数</span>
            <span>下载中</span>
            <span>上传中</span>
            <span>做种中</span>
            <span>已暂停</span>
          </div>
          <div v-for="d in dlView" :key="d.name" class="dm-dash__dlrow">
            <span class="dm-dash__dlname" :class="{ bad: !d.ok }" :title="d.name">
              <i class="dm-dash__tag" :style="{ background: dlColor(d.name) }" />{{ d.name }}<template v-if="!d.ok">（连接失败）</template>
            </span>
            <span>{{ d.ok ? d.all : '—' }}</span>
            <span>{{ d.ok ? d.downloading : '—' }}</span>
            <span>{{ d.ok ? d.uploading : '—' }}</span>
            <span>{{ d.ok ? d.seeding : '—' }}</span>
            <span>{{ d.ok ? d.paused : '—' }}</span>
          </div>
        </div>

      <!-- 可上下滑动的榜单区：固定高度刚好展示 3 条下载 + 3 条上传，超出滑动 -->
      <div v-if="showDown" class="dm-dash__scroll" tabindex="0">
        <!-- 正在下载 TOP10（按下载速度降序，速度大在前） -->
        <div v-if="downView.length" class="dm-dash__list">
          <div class="dm-dash__sub">正在下载 TOP{{ downView.length }}</div>
          <div v-for="r in downView" :key="'d' + r.hash" class="dm-dash__row">
            <span class="dm-dash__name" :title="r.name"><i class="dm-dash__tag" :style="{ background: dlColor(r.downloader) }" />{{ shortName(r.name) }}</span>
            <span class="dm-dash__pct">{{ Number(r.progress || 0).toFixed(1) }}%</span>
            <span class="dm-dash__bar"><i :style="{ width: Math.min(Number(r.progress || 0), 100) + '%' }" /></span>
            <span class="dm-dash__sp dl">{{ fmtSpeed(r.dlspeed) }}</span>
          </div>
        </div>

        <!-- 正在上传 TOP10（按上传速度降序，速度大在前） -->
        <div v-if="upView.length" class="dm-dash__list">
          <div class="dm-dash__sub">正在上传 TOP{{ upView.length }}</div>
          <div v-for="r in upView" :key="'u' + r.hash" class="dm-dash__row">
            <span class="dm-dash__name" :title="r.name"><i class="dm-dash__tag" :style="{ background: dlColor(r.downloader) }" />{{ shortName(r.name) }}</span>
            <span class="dm-dash__pct">R' {{ fmtRatio(r.ratio) }}</span>
            <span class="dm-dash__bar up"><i :style="upBarStyle(r)" /></span>
            <span class="dm-dash__sp ul">{{ fmtSpeed(r.upspeed) }}</span>
          </div>
        </div>

        <div v-if="loaded && !downView.length && !upView.length" class="dm-dash__empty">
          当前没有下载或上传中的任务
        </div>
      </div>
      <!-- ================= PT 站点数据（新增区块，上方内容未改动） ================= -->
      <!-- 数据统计：8 指标 + 日期条 + 站点/粒度 + 流量折线 + 周期明细 -->
      <div v-if="showStats" class="dm-stats">
        <div class="dm-stats__cards">
          <div v-for="c in statCards" :key="c.label" class="dm-stats__card">
            <span class="dm-stats__label">{{ c.label }}</span>
            <span class="dm-stats__valwrap">
              <b class="dm-stats__value" :class="c.tone ? 'is-' + c.tone : ''">{{ c.num }}</b>
              <span v-if="c.unit" class="dm-stats__unit">{{ c.unit }}</span>
            </span>
          </div>
        </div>

        <div v-if="statPeriods.length" class="dm-stats__dates" role="tablist" aria-label="统计周期">
          <button v-for="(p, i) in statPeriods" :key="p.key" type="button"
                  class="dm-stats__date" :class="{ on: statSelIdx === i }"
                  :aria-selected="statSelIdx === i" @click="statSelIdx = i">{{ p.label }}</button>
        </div>

        <div class="dm-stats__controls">
          <VSelect v-model="statSiteModel" :items="statSiteOptions" item-title="title" item-value="value"
                   density="compact" variant="outlined" hide-details
                   class="dm-stats__site-sel" placeholder="全部站点" />
          <div class="dm-stats__gran">
            <button v-for="g in [{ k: 'day', t: '日' }, { k: 'week', t: '周' }, { k: 'month', t: '月' }]"
                    :key="g.k" type="button" class="dm-stats__gran-btn"
                    :class="{ on: statGran === g.k }" @click="statGran = g.k">{{ g.t }}</button>
          </div>
        </div>

        <div class="dm-stats__block">
          <div class="dm-stats__blockhead">
            <strong>{{ statChartTitle }}</strong>
            <span>
              {{ statChart.dataDay || (statCur ? statCur.label : '') }}
              <em v-if="statChart.fallback" class="dm-stats__fb">今日无采样，取最近有数据日</em>
            </span>
          </div>
          <div v-if="statChart.hasData" class="dm-stats__chart-wrap">
            <div class="dm-stats__ylab">
              <span v-for="(a, yi) in statChart.axis" :key="'y' + yi" :style="{ top: a.pct + '%' }">{{ a.v }}</span>
            </div>
            <div class="dm-stats__plot">
              <div class="dm-stats__canvas">
                <svg class="dm-stats__svg" viewBox="0 0 1000 260" preserveAspectRatio="none" aria-hidden="true">
                  <line v-for="(a, gi) in statChart.axis" :key="'gy' + gi" x1="0" :y1="a.y" x2="1000" :y2="a.y" class="dm-stats__grid" />
                  <line v-for="(t, gj) in statChart.ticks" :key="'gx' + gj" :x1="t.x" y1="0" :x2="t.x" y2="260" class="dm-stats__grid" />
                  <path :d="statChart.upPath" class="dm-stats__line up" />
                  <path :d="statChart.downPath" class="dm-stats__line down" />
                </svg>
              </div>
              <div class="dm-stats__xaxis">
                <span class="dm-stats__xunit">{{ statChart.xUnit }}</span>
                <span v-for="(t, ti) in statChart.ticks" :key="ti" :style="{ insetInlineStart: (t.x / 1000 * 100) + '%' }">{{ t.label }}</span>
              </div>
            </div>
          </div>
          <div v-else class="dm-stats__empty dm-stats__empty--chart">暂无该周期数据</div>
          <div class="dm-stats__legend"><i class="up"></i>上传<i class="down dash"></i>下载</div>
        </div>

        <div class="dm-stats__block">
          <div class="dm-stats__blockhead">
            <strong>{{ statSelSite || '全部站点' }}·周期明细</strong>
            <span>共 {{ statDetail.length }} 站</span>
          </div>
          <div v-if="statDetail.length" class="dm-stats__table">
            <div class="dm-stats__tr dm-stats__tr--head">
              <span>站点</span><span>累计数据</span><span>周期增量</span><span>分享率</span><span>魔力</span><span>做种数</span><span>做种体积</span>
            </div>
            <div v-for="r in statDetail" :key="r.name" class="dm-stats__tr">
              <span class="dm-stats__site" :title="r.domain || r.name">
                <i class="dm-stats__dot" :style="{ background: dlColor(r.name) }" />
                <a v-if="r.domain" class="dm-jump" :style="{ color: dlColor(r.name) }" :href="'https://' + r.domain" target="_blank" rel="noopener noreferrer">{{ r.name }}<svg class="dm-jump__icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9M11 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg></a>
                <span v-else class="dm-stats__name" :style="{ color: dlColor(r.name) }">{{ r.name }}</span>
              </span>
              <span>{{ fmtSize(r.total) }}</span>
              <span><em class="is-up">↑{{ Number(r.incUp).toFixed(2) }}</em> <em class="is-down">↓{{ Number(r.incDown).toFixed(2) }}</em></span>
              <span>{{ fmtRatio(r.ratio) }}</span>
              <span>{{ r.bonus == null ? '—' : fmtNum(r.bonus) }}</span>
              <span>{{ r.seeding == null ? '—' : fmtNum(r.seeding) }}</span>
              <span>{{ fmtSize(r.seedingSize) }}</span>
            </div>
          </div>
          <div v-else class="dm-stats__empty">暂无站点数据</div>
        </div>
      </div>

      <div v-if="showTraffic || showSites" class="dm-pt" :class="{ 'is-fill': showSites && !showTraffic, 'is-top': !showDown }">
        <!-- 冻结区：下载/上传 + 搜索栏，随滚动固定在顶部 -->
        <div class="dm-pt__headbar">
          <div v-if="showTraffic || showSites" class="dm-pt__head">
            <div class="dm-dash__head-copy">
              <div class="dm-dash__title">下载/上传速度</div>
              <div class="dm-dash__subtitle">Download / Upload Speed</div>
            </div>
            <div class="dm-dash__right">
              <div class="dm-dash__speed">
                <span class="dm-dash__spd dl"><b>下载</b><em>DL</em>↓ {{ fmtSpeed(stat.dlspeed) }}</span>
                <span class="dm-dash__spd ul"><b>上传</b><em>UL</em>↑ {{ fmtSpeed(stat.upspeed) }}</span>
              </div>
              <span class="dm-dash__updated">Updated {{ siteUpdated || updatedAt || '—' }}</span>
            </div>
          </div>
          <!-- 站点数据：搜索栏（与下载/上传一起冻结） -->
          <div v-if="showSites" class="dm-pt__search">
            <input v-model="siteQuery" type="search" class="dm-pt__search-input"
                   placeholder="搜索站点名称…" />
            <span class="dm-pt__search-count">{{ siteRowsFiltered.length }} / {{ siteRows.length }}</span>
            <button v-if="siteQuery" type="button" class="dm-pt__search-clear" @click="siteQuery = ''">清除</button>
          </div>
        </div>

        <div v-if="siteErr" class="dm-dash__notice">{{ siteErr }}</div>

        <!-- ① 8 个数据版块：2 行 × 4 -->

        <!-- 站点筛选与 TOP N / 区间：置于 8 个数据框下方 -->

        <!-- ② 三层圆环（外环=上传 / 中环=下载 / 内圈=数值）+ TOP6 站点 -->
        <div v-if="showTraffic" class="dm-pt__block">
          <div class="dm-pt__block-title">今日站点流量占比</div>
          <div class="dm-pt__pies">
          <div class="dm-pt__pie-box">
            <div class="dm-pt__donut">
              <svg class="dm-pt__donut-svg" viewBox="0 0 140 140">
                <circle v-for="seg in donut.up" :key="'u' + seg.key" cx="70" cy="70" :r="60"
                        class="dm-pt__ring" :stroke="seg.color"
                        :stroke-dasharray="seg.dash" :stroke-dashoffset="seg.offset"
                        transform="rotate(-90 70 70)" />
                <circle v-for="seg in donut.down" :key="'d' + seg.key" cx="70" cy="70" :r="RING_DOWN_R"
                        class="dm-pt__ring" :stroke="seg.color"
                        :stroke-dasharray="seg.dash" :stroke-dashoffset="seg.offset"
                        transform="rotate(-90 70 70)" />
              </svg>
              <div class="dm-pt__donut-hole">
                <span class="dm-pt__hole-row"><em class="is-up" aria-label="上传">▲</em><b>{{ pieUpNum }}</b><i>GB</i></span>
                <span class="dm-pt__hole-line" />
                <span class="dm-pt__hole-row"><em class="is-down" aria-label="下载">▼</em><b>{{ pieDownNum }}</b><i>GB</i></span>
              </div>
            </div>
            <div class="dm-pt__ring-legend"><span>外环 上传</span><span>内环 下载</span></div>
          </div>
          <div class="dm-pt__top6">
            <div v-for="t in top6" :key="t.name" class="dm-pt__top6-item">
              <span class="dm-pt__top6-name"><i :style="{ background: t.color }" />{{ t.name }}</span>
              <span class="dm-pt__top6-val"><b class="g">{{ toGb(t.today_up) }}</b><i>GB</i><span class="sep">/</span><b class="b">{{ toGb(t.today_down) }}</b><i>GB</i></span>
            </div>
            <div v-if="!top6.length" class="dm-pt__empty">暂无今日流量</div>
          </div>
          </div>
        </div>

        <!-- ③ 两张折线图：近 7 日各站点趋势（线色 = 站点圆点色） -->
        <div v-if="showTraffic" class="dm-pt__pair">
          <div class="dm-pt__box">
            <div class="dm-pt__cap">近 {{ rangeDays }} 日上传 · 各站点</div>
            <div class="dm-pt__chart">
              <div class="dm-pt__tags">
                <span v-for="l in week.upLabels" :key="'ul' + l.name" class="dm-pt__tag"
                      :class="{ 'is-focus': focusSite === l.name, 'is-dim': l.dim }"
                       @click="toggleFocus(l.name)">
                  <i :style="{ background: l.color }" /><span class="dm-pt__lbl">{{ l.head }}<em v-if="l.tail" class="dm-pt__fade">{{ l.tail }}</em></span>
                </span>
              </div>
              <div class="dm-pt__ylab">
                <span v-for="(a, i) in week.upAxis" :key="'uy' + i" :style="{ top: a.pct + '%' }">{{ a.v }}</span>
              </div>
              <div class="dm-pt__plot">
                <div class="dm-pt__canvas">
                  <svg class="dm-pt__svg dm-pt__svg--tall" viewBox="0 0 214 216" preserveAspectRatio="none">
                    <line v-for="(a, i) in week.upAxis" :key="'gy' + i" x1="0" :y1="a.y" x2="214" :y2="a.y" class="dm-pt__gridline" />
                    <line v-for="(t, i) in week.ticks" :key="'gx' + i" :x1="t.x" y1="0" :x2="t.x" y2="216" class="dm-pt__gridline" />
                    <path v-for="s in week.upLines" :key="'u' + s.name" :d="s.path" class="dm-pt__path"
                          :style="{ stroke: s.color, opacity: s.dim ? 0.15 : 1 }" />
                  </svg>
                </div>
                <div class="dm-pt__xaxis"><span class="dm-pt__unit">GB/日期</span><span v-for="(t, i) in week.ticks" :key="'ud' + i" class="dm-pt__xtick is-tilt" :style="{ insetInlineStart: (t.x / 214 * 100).toFixed(2) + '%' }">{{ t.label }}</span></div>
              </div>
            </div>
          </div>
          <div class="dm-pt__box">
            <div class="dm-pt__cap">近 {{ rangeDays }} 日下载 · 各站点</div>
            <div class="dm-pt__chart">
              <div class="dm-pt__tags">
                <span v-for="l in week.downLabels" :key="'dl' + l.name" class="dm-pt__tag"
                      :class="{ 'is-focus': focusSite === l.name, 'is-dim': l.dim }"
                       @click="toggleFocus(l.name)">
                  <i :style="{ background: l.color }" /><span class="dm-pt__lbl">{{ l.head }}<em v-if="l.tail" class="dm-pt__fade">{{ l.tail }}</em></span>
                </span>
              </div>
              <div class="dm-pt__ylab">
                <span v-for="(a, i) in week.downAxis" :key="'dy' + i" :style="{ top: a.pct + '%' }">{{ a.v }}</span>
              </div>
              <div class="dm-pt__plot">
                <div class="dm-pt__canvas">
                  <svg class="dm-pt__svg dm-pt__svg--tall" viewBox="0 0 214 216" preserveAspectRatio="none">
                    <line v-for="(a, i) in week.downAxis" :key="'gy2' + i" x1="0" :y1="a.y" x2="214" :y2="a.y" class="dm-pt__gridline" />
                    <line v-for="(t, i) in week.ticks" :key="'gx2' + i" :x1="t.x" y1="0" :x2="t.x" y2="216" class="dm-pt__gridline" />
                    <path v-for="s in week.downLines" :key="'d' + s.name" :d="s.path" class="dm-pt__path"
                          :style="{ stroke: s.color, opacity: s.dim ? 0.15 : 1 }" />
                  </svg>
                </div>
                <div class="dm-pt__xaxis"><span class="dm-pt__unit">GB/日期</span><span v-for="(t, i) in week.ticks" :key="'dd' + i" class="dm-pt__xtick is-tilt" :style="{ insetInlineStart: (t.x / 214 * 100).toFixed(2) + '%' }">{{ t.label }}</span></div>
              </div>
            </div>
          </div>
        </div>

        <!-- ④ 做种分布：散点图（横轴做种人数 / 纵轴单种体积 GB，按站点分色）-->
        <div v-if="showTraffic" class="dm-pt__pair dm-pt__pair--single">
          <div class="dm-pt__box">
            <div class="dm-pt__cap">做种分布 | {{ seedScatter.total }} 个种子</div>
            <div v-if="seedScatter.hasData" class="dm-pt__chart">
              <div class="dm-pt__tags">
                <span v-for="l in seedScatter.labels" :key="'ss' + l.name" class="dm-pt__tag" @click="toggleFocus(l.name)">
                  <i :style="{ background: l.color }" /><span class="dm-pt__lbl">{{ l.head }}<em v-if="l.tail" class="dm-pt__fade">{{ l.tail }}</em></span>
                </span>
              </div>
              <div class="dm-pt__ylab">
                <span v-for="t in seedScatter.yTicks" :key="'sy' + t.v" :style="{ top: t.pct + '%' }">{{ t.v }}</span>
              </div>
              <div class="dm-pt__plot">
                <div class="dm-pt__canvas">
                  <svg class="dm-pt__svg dm-pt__svg--tall" viewBox="0 0 214 216" preserveAspectRatio="none">
                    <line v-for="t in seedScatter.yTicks" :key="'sgh' + t.v" x1="0" :y1="t.y" x2="214" :y2="t.y" class="dm-pt__gridline" />
                    <line v-for="t in seedScatter.xTicks" :key="'sgv' + t.v" :x1="(214 * t.pct / 100).toFixed(1)" y1="0"
                          :x2="(214 * t.pct / 100).toFixed(1)" y2="216" class="dm-pt__gridline" />
                    <g v-for="s in seedScatter.sites" :key="'ss-' + s.name">
                      <circle v-for="(d, di) in s.dots" :key="'sd' + di"
                              :cx="d.x" :cy="d.y" r="1.1" :fill="s.color" opacity="0.85" />
                    </g>
                  </svg>
                </div>
                <div class="dm-pt__xaxis">
                  <span class="dm-pt__unit">GB/人数</span>
                  <span v-for="t in seedScatter.xTicks" :key="'sx' + t.v" class="dm-pt__xtick is-tilt"
                        :style="{ insetInlineStart: t.pct + '%' }">{{ t.v }}</span>
                </div>
              </div>
            </div>
            <div v-else class="dm-pt__empty">暂无做种分布数据</div>
          </div>
        </div>

        <!-- ⑤ 历史流量：各站点累计曲线（实线上传 / 虚线下载，GB）-->
        <div v-if="showTraffic" class="dm-pt__pair dm-pt__pair--single">
          <div class="dm-pt__box">
            <div class="dm-pt__cap">历史流量 | 实线上传 / 虚线下载</div>
            <div v-if="historyChart.hasData" class="dm-pt__chart">
              <div class="dm-pt__tags">
                <span v-for="l in historyChart.labels" :key="'hs' + l.name" class="dm-pt__tag" @click="toggleFocus(l.name)">
                  <i :style="{ background: l.color }" /><span class="dm-pt__lbl">{{ l.head }}<em v-if="l.tail" class="dm-pt__fade">{{ l.tail }}</em></span>
                </span>
              </div>
              <div class="dm-pt__ylab">
                <span v-for="t in historyChart.yTicks" :key="'hy' + t.v" :style="{ top: t.pct + '%' }">{{ t.v }}</span>
              </div>
              <div class="dm-pt__plot">
                <div class="dm-pt__canvas">
                  <svg class="dm-pt__svg dm-pt__svg--tall" viewBox="0 0 214 216" preserveAspectRatio="none">
                    <line v-for="t in historyChart.yTicks" :key="'hgh' + t.v" x1="0" :y1="t.y" x2="214" :y2="t.y" class="dm-pt__gridline" />
                    <line v-for="(t, i) in historyChart.xTicks" :key="'hgv' + i" :x1="(214 * t.pct / 100).toFixed(1)" y1="0"
                          :x2="(214 * t.pct / 100).toFixed(1)" y2="216" class="dm-pt__gridline" />
                    <path v-for="l in historyChart.lines" :key="'hl-' + l.key" :d="l.path"
                          class="dm-pt__path" :style="{ stroke: l.color, strokeDasharray: l.dash || undefined }" />
                  </svg>
                </div>
                <div class="dm-pt__xaxis">
                  <span class="dm-pt__unit">GB/日期</span>
                  <span v-for="(t, i) in historyChart.xTicks" :key="'hx' + i" class="dm-pt__xtick is-tilt"
                        :style="{ insetInlineStart: t.pct + '%' }">{{ t.label }}</span>
                </div>
              </div>
            </div>
            <div v-else class="dm-pt__empty">暂无历史流量数据</div>
          </div>
        </div>

        <!-- ④ 站点数据：弧角卡片，横向两列起（窄屏回落单列） -->
        <div v-if="showSites" class="dm-pt__cards">
          <div v-for="s in siteRowsFiltered" :key="s.domain" class="dm-pt__card" :title="s.domain">
            <!-- 站点名：加粗，圆点与图表配色同源 -->
            <div class="dm-pt__card-head">
              <i :style="{ background: dlColor(s.name) }" />
              <a v-if="s.domain" class="dm-jump" :href="'https://' + s.domain" target="_blank" rel="noopener noreferrer" :title="'打开 ' + s.domain">
                <b :style="{ color: dlColor(s.name) }">{{ s.name }}</b><svg class="dm-jump__icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9M11 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
              </a>
              <b v-else :style="{ color: dlColor(s.name) }">{{ s.name }}</b>
            </div>

            <div class="dm-pt__card-sep" />

            <!-- 传下载 2 列 × 3 行：标题绿/蓝，数值绿/蓝 -->
            <div class="dm-pt__card-grid">
              <div class="dm-pt__card-cell">
                <span class="g">今日上传</span><b class="g">{{ valSize(s.today_up) }}</b>
              </div>
              <div class="dm-pt__card-cell">
                <span class="b">今日下载</span><b class="b">{{ valSize(s.today_down) }}</b>
              </div>
              <div class="dm-pt__card-cell">
                <span class="g">累计上传</span><b class="g">{{ valSize(s.up) }}</b>
              </div>
              <div class="dm-pt__card-cell">
                <span class="b">累计下载</span><b class="b">{{ valSize(s.down) }}</b>
              </div>
              <div class="dm-pt__card-cell">
                <span>做种数量</span><b>{{ valSeeding(s.seeding) }} 个</b>
              </div>
              <div class="dm-pt__card-cell">
                <span>做种体积</span><b>{{ valSize(s.seeding_size) }}</b>
              </div>
            </div>

            <div class="dm-pt__card-sep" />

            <!-- 四项积分数据：分享率按区间着色 -->
            <div class="dm-pt__card-rows">
              <div>分享率：<b :class="ratioTone(s.ratio)">{{ valNum(s.ratio, 2) }}</b></div>
              <div>魔力值：<b>{{ valNum(s.bonus) }}</b></div>
              <div>预计时魔：<b>{{ valNum(s.est_hourly) }}</b></div>
              <div>做种积分：<b>{{ valNum(s.seed_points) }}</b></div>
            </div>
          </div>
          <div v-if="!siteRows.length" class="dm-pt__empty">暂无站点数据</div>
        </div>
    </div>

      </div><!-- /dm-panel -->

      <!-- 筛选条：站点 / TOP / 日期，集中置于下方，全部用下拉菜单 -->
      <div v-if="showTraffic" class="dm-pt__filterbar">
        <details class="dm-pt__dd dm-pt__dd--sites">
          <summary>
            <span class="dm-pt__dd-key">站点</span>
            <span class="dm-pt__dd-val">{{ selectedSites.length ? `已选 ${selectedSites.length}` : '全部' }}</span>
          </summary>
          <div class="dm-pt__dd-menu">
            <button type="button" class="dm-pt__dd-all" @click="clearSites()">显示全部站点</button>
            <label v-for="c in siteChips" :key="'dd' + c.name" class="dm-pt__dd-item">
              <input type="checkbox" :checked="selectedSites.includes(c.name)" @change="toggleSite(c.name)">
              <i :style="{ background: c.color }" />
              <span class="dm-pt__dd-name">{{ c.name }}</span>
            </label>
          </div>
        </details>

        <details class="dm-pt__dd dm-pt__dd--pick">
          <summary>
            <span class="dm-pt__dd-key">TOP</span>
            <span class="dm-pt__dd-val">{{ topN >= 999 ? '全部' : 'TOP' + topN }}</span>
          </summary>
          <div class="dm-pt__dd-menu dm-pt__dd-menu--pick">
            <button v-for="n in [3, 5, 10, 999]" :key="'st' + n" type="button"
                    class="dm-pt__dd-item" :class="{ 'is-on': topN === n }"
                    @click="pickAndClose('top', n)">{{ n >= 999 ? '全部' : 'TOP' + n }}</button>
          </div>
        </details>

        <details class="dm-pt__dd dm-pt__dd--pick">
          <summary>
            <span class="dm-pt__dd-key">日期</span>
            <span class="dm-pt__dd-val">{{ rangeDays >= 999 ? '全部' : rangeDays + ' 天' }}</span>
          </summary>
          <div class="dm-pt__dd-menu dm-pt__dd-menu--pick">
            <button v-for="d in [7, 15, 30, 999]" :key="'sd' + d" type="button"
                    class="dm-pt__dd-item" :class="{ 'is-on': rangeDays === d }"
                    @click="pickAndClose('range', d)">{{ d >= 999 ? '全部' : d + ' 天' }}</button>
          </div>
        </details>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'

const props = defineProps({
  api: { type: Object, default: () => ({}) },
  config: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: 'DownloadMonitor' },
  sourcePluginId: { type: String, default: '' },
  nativeSubscribe: { type: Function, default: null },
  allowRefresh: { type: Boolean, default: true },
  // 'full' 原样 | 'download' 仅下载区 | 'traffic' 仅流量图表 | 'sites' 仅站点明细表
  mode: { type: String, default: 'full' },
})

// 内部板块 tab：mode='full'（首页仪表盘 / 独立仪表盘）时由 tab 切换；
// mode 为 traffic/sites/download 时（Page.vue 复用）直接锁定对应板块、不显示 tab。
const TAB_STORE_KEY = 'dm_dash_tab_v1'
function readTabStore() {
  try {
    const v = localStorage.getItem(TAB_STORE_KEY)
    return v === 'traffic' || v === 'sites' || v === 'download' || v === 'stats' ? v : 'download'
  } catch { return 'download' }
}
const innerTab = ref(readTabStore())
let tabSilent = false            // 静默测量期间不写 localStorage，避免把用户选择覆盖掉
watch(innerTab, (v) => {
  if (tabSilent) return
  try { localStorage.setItem(TAB_STORE_KEY, v) } catch { /* 忽略容量错误 */ }
})
const showTabs = computed(() => props.mode === 'full')
const showDown = computed(() => {
  if (props.mode === 'traffic' || props.mode === 'sites') return false
  if (props.mode === 'download') return true
  return innerTab.value === 'download'
})
const showTraffic = computed(() => {
  if (props.mode === 'traffic') return true
  if (props.mode === 'sites' || props.mode === 'download') return false
  return innerTab.value === 'traffic'
})
const showSites = computed(() => {
  if (props.mode === 'sites') return true
  if (props.mode === 'traffic' || props.mode === 'download') return false
  return innerTab.value === 'sites'
})
const showStats = computed(() => {
  if (props.mode === 'stats') return true
  if (props.mode === 'traffic' || props.mode === 'sites' || props.mode === 'download') return false
  return innerTab.value === 'stats'
})

const API = '/api/v1/plugin/'
const TOP_N = 10
const CACHE_KEY = 'dm-dash-cache-v2'
const ERR_GRACE_MS = 10 * 60 * 1000      // 10 分钟内取数失败不提示

/* ---------- 本地快照：宿主重挂组件时立即还原，刷新过程不出现空白/归零 ---------- */
function readCache() {
  try {
    const c = JSON.parse(localStorage.getItem(CACHE_KEY) || 'null')
    if (c && typeof c === 'object' && c.stat) return c
  } catch { /* ignore */ }
  return null
}
const cache = readCache()

const loading = ref(false)        // 仅内部使用，界面无刷新按钮
const loaded = ref(!!cache)
const err = ref('')
const nowTs = ref(Date.now())
const lastOkTs = ref(Number(cache?.lastOkTs || 0))
const updatedAt = ref(cache?.updatedAt || '')
const downloaders = ref(cache?.downloaders || [])
const rows = ref([])              // 原始行只留内存，不落盘
const stat = ref(cache?.stat || { all: 0, downloading: 0, seeding: 0, paused: 0, dlspeed: 0, upspeed: 0 })
const snapDown = ref(cache?.downTop || [])
const snapUp = ref(cache?.upTop || [])
const snapDl = ref(cache?.dlRows || [])
let timer = null

/* 只有「距上次成功超过 10 分钟」才显示失败提示 */
const showErr = computed(() =>
  !!err.value && (!lastOkTs.value || nowTs.value - lastOkTs.value > ERR_GRACE_MS)
)

function getToken() {
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const v = localStorage.getItem(localStorage.key(i) || '') || ''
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

function slim(list) {
  return list.map(r => ({
    hash: r.hash, name: r.name, progress: r.progress, downloader: r.downloader || '',
    dlspeed: r.dlspeed, upspeed: r.upspeed, ratio: r.ratio,
  }))
}

/* 按某个速度字段降序取前 N（速度大在前） */
function pickBy(list, field) {
  return slim(
    list
      .filter(r => Number(r[field] || 0) > 0)
      .sort((a, b) => Number(b[field] || 0) - Number(a[field] || 0))
      .slice(0, TOP_N)
  )
}

/* 每个下载器一行：任务总数 / 下载中 / 上传中 / 做种中 / 已暂停 */
function buildDlRows(list, dls) {
  const map = {}
  list.forEach(r => {
    const k = r.downloader || '未知'
    const m = map[k] || (map[k] = { all: 0, downloading: 0, uploading: 0, seeding: 0, paused: 0 })
    m.all++
    if (r.state === 'downloading') m.downloading++
    if (r.state === 'seeding') m.seeding++
    if (r.state === 'paused') m.paused++
    if (Number(r.upspeed || 0) > 0 && Number(r.dlspeed || 0) <= 0) m.uploading++
  })
  const named = (dls || []).map(d => d.name).filter(Boolean)
  Object.keys(map).forEach(k => { if (!named.includes(k)) named.push(k) })
  return named.map(n => {
    const info = (dls || []).find(d => d.name === n)
    const m = map[n] || { all: 0, downloading: 0, uploading: 0, seeding: 0, paused: 0 }
    return { name: n, ok: info ? info.ok !== false : true, ...m }
  })
}

function saveCache(nextStat, downList, upList, dlList) {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify({
      stat: nextStat, updatedAt: updatedAt.value, lastOkTs: lastOkTs.value,
      downloaders: downloaders.value, downTop: downList, upTop: upList, dlRows: dlList,
    }))
  } catch { /* 容量不足忽略 */ }
}

async function load(force = false) {
  if (loading.value) return       // 静默轮询：不并发、不动已有数据
  loading.value = true
  nowTs.value = Date.now()
  try {
    const q = force ? '?force=1' : ''
    const headers = {}
    const tok = getToken()
    if (tok) headers.Authorization = `Bearer ${tok}`
    const r = await fetch(`${API}${props.pluginId || 'DownloadMonitor'}/torrents${q}`,
      { headers, credentials: 'same-origin' })
    if (!r.ok) throw new Error(`HTTP ${r.status}`)
    const d = await r.json()
    const list = d.rows || []
    // 拿到空数据时不清屏，避免刷新瞬间「数据丢失」
    if (!list.length && loaded.value) {
      err.value = '本次未取到任务数据，已保留上次结果'
      return
    }
    downloaders.value = d.downloaders || []
    const nextStat = d.stats || {
      all: list.length,
      downloading: list.filter(x => x.state === 'downloading').length,
      seeding: list.filter(x => x.state === 'seeding').length,
      paused: list.filter(x => x.state === 'paused').length,
      dlspeed: list.reduce((s, x) => s + Number(x.dlspeed || 0), 0),
      upspeed: list.reduce((s, x) => s + Number(x.upspeed || 0), 0),
    }
    const down = pickBy(list, 'dlspeed')
    const up = pickBy(list, 'upspeed')
    const dlRows = buildDlRows(list, downloaders.value)
    rows.value = list
    stat.value = nextStat
    snapDown.value = down
    snapUp.value = up
    snapDl.value = dlRows
    loaded.value = true
    err.value = ''
    lastOkTs.value = Date.now()
    updatedAt.value = new Date().toLocaleTimeString()
    saveCache(nextStat, down, up, dlRows)
  } catch (e) {
    err.value = `读取失败：${e?.message || e}`   // 只记错误，数值与列表全部保留
  } finally {
    loading.value = false
  }
}

const downView = computed(() => (rows.value.length ? pickBy(rows.value, 'dlspeed') : snapDown.value))
const upView = computed(() => (rows.value.length ? pickBy(rows.value, 'upspeed') : snapUp.value))
const dlView = computed(() => (rows.value.length ? buildDlRows(rows.value, downloaders.value) : snapDl.value))

/* 上传进度条：保留原蓝色底，分享率每 +1 覆盖一层明度更低的蓝；分享率 ≥10 整条转橙 */
function upBarStyle(r) {
  const pct = Math.min(Number(r.progress || 0), 100)
  const ratio = Number(r.ratio || 0)
  // 10 档蓝：A(1档 60%) B(2档 56%) C(3档 52%) … 每档 -4%，10档 24%；R'≥10 整条转橙
  // 当前档颜色按分享率的小数部分从左侧逐渐覆盖，剩余部分保留上一档颜色
  // 例：R'=0.2 → BBAAAAAAAA；R'=1.0 → BBBBBBBBBB；R'=1.3 → CCCBBBBBBB
  if (ratio >= 10) return { width: pct + '%', backgroundColor: '#f59e0b' }
  if (ratio <= 0) return { width: pct + '%', backgroundColor: 'hsl(217 91% 60%)' }
  const t = Math.min(Math.floor(ratio) + 1, 9)              // 当前档位 1~9
  const f = ratio >= 9 ? 1 : ratio - Math.floor(ratio)      // 当前档已覆盖比例
  const cur = `hsl(217 91% ${60 - t * 4}%)`
  const prev = `hsl(217 91% ${60 - (t - 1) * 4}%)`
  if (f >= 1) return { width: pct + '%', backgroundColor: cur }
  if (f <= 0) return { width: pct + '%', backgroundColor: prev }
  // 两档颜色交界处插 1px 分隔线 rgb(20,0,90)，用于区分色段
  const x = (f * 100).toFixed(2)
  const SEP = 'rgba(255, 255, 255, .4)'   // 白色细线 40% 透明度：在 24%~60% 各档蓝上可辨又不抢眼
  return {
    width: pct + '%',
    background: `linear-gradient(90deg, ${cur} 0 calc(${x}% - 0.5px), ${SEP} calc(${x}% - 0.5px), ${SEP} calc(${x}% + 0.5px), ${prev} calc(${x}% + 0.5px) 100%)`,
  }
}

/* 下载器色标：同一下载器恒定同色、新增下载器自动分配；明度与下载绿/上传蓝同档 */
function dlColor(name) {
  const s = String(name || '')
  let h = 2166136261
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) }
  return `hsl(${(h >>> 0) % 360} 75% 50%)`
}

function shortName(n) {
  const s = String(n || '')
  return s.length > 40 ? s.slice(0, 40) + '…' : s
}

function fmtSpeed(v) {
  const n = Number(v || 0)
  if (n <= 0) return '0 B/s'
  const u = ['B/s', 'KB/s', 'MB/s', 'GB/s']
  let i = 0
  let x = n
  while (x >= 1024 && i < u.length - 1) { x /= 1024; i++ }
  return `${x.toFixed(x >= 100 ? 0 : 1)} ${u[i]}`
}

function fmtRatio(v) {
  const n = Number(v || 0)
  if (!n) return '0.00'
  return n >= 100 ? n.toFixed(0) : n.toFixed(2)
}

/* ================= PT 站点数据 ================= */
/* 快照先读：保证组件重挂/刷新瞬间数据仍可见（与下载任务监控同一套防丢做法） */
const PT_CACHE_KEY = 'dm-pt-cache-v1'
function readPtCache() {
  try {
    const c = JSON.parse(localStorage.getItem(PT_CACHE_KEY) || 'null')
    if (c && typeof c === 'object' && c.summary && Array.isArray(c.sites) && c.sites.length) return c
  } catch { /* ignore */ }
  return null
}
const ptCache = readPtCache()
const ptLastOkTs = ref(Number(ptCache?.lastOkTs || 0))

const siteLoaded = ref(!!ptCache)
const siteErr = ref('')
const siteUpdated = ref(ptCache?.updated || '')
const siteSummary = ref(ptCache?.summary || {})
const siteRows = ref(ptCache?.sites || [])
/* 站点搜索：按站点名过滤卡片（搜索栏冻结在下载/上传下方） */
const siteQuery = ref('')
const siteRowsFiltered = computed(() => {
  const q = String(siteQuery.value || '').trim().toLowerCase()
  const rows = siteRows.value || []
  if (!q) return rows
  return rows.filter((r) => {
    const name = String((r && r.name) || '').toLowerCase()
    const dom = String((r && r.domain) || '').toLowerCase()
    return name.includes(q) || dom.includes(q)
  })
})
const weekRaw = ref(ptCache?.weekRaw || ptCache?.week || { days: [], sites: [] })   // 原始序列（未经筛选）
const seedRaw = ref(ptCache?.seedScatter || [])                                        // 做种散点（按站点）
const historyRaw = ref(ptCache?.history || { days: [], up: [], down: [], sites: [] })  // 历史流量（按站点）

/* 折线图筛选状态（A 点击高亮 / B TOP N / C 站点多选 / D 时间范围），存本地不丢 */
const PT_FILTER_KEY = 'dm-pt-filter-v1'
function readFilter() {
  try {
    const f = JSON.parse(localStorage.getItem(PT_FILTER_KEY) || 'null')
    if (f && typeof f === 'object') return f
  } catch { /* ignore */ }
  return {}
}
const savedFilter = readFilter()
const topN = ref(Number(savedFilter.topN) || 10)
const rangeDays = ref([7, 15, 30, 999].includes(Number(savedFilter.rangeDays)) ? Number(savedFilter.rangeDays) : 30)
const selectedSites = ref(Array.isArray(savedFilter.selectedSites) ? savedFilter.selectedSites : [])
const focusSite = ref('')

function saveFilter() {
  try {
    localStorage.setItem(PT_FILTER_KEY, JSON.stringify({
      topN: topN.value, rangeDays: rangeDays.value, selectedSites: selectedSites.value,
    }))
  } catch { /* ignore */ }
}
function toggleSite(name) {
  const list = [...selectedSites.value]
  const index = list.indexOf(name)
  if (index >= 0) list.splice(index, 1)
  else list.push(name)
  selectedSites.value = list
  focusSite.value = ''
  saveFilter()
}
function closeDropdowns(e) {
  const t = e.target
  document.querySelectorAll('details.dm-pt__dd[open]').forEach((d) => {
    if (!t || !d.contains(t)) d.removeAttribute('open')
  })
}

/* 下拉里选完即收起 */
function pickAndClose(kind, value) {
  if (kind === 'top') setTopN(value)
  else setRange(value)
  document.querySelectorAll('details.dm-pt__dd[open]').forEach((d) => d.removeAttribute('open'))
}

function clearSites() {
  selectedSites.value = []
  focusSite.value = ''
  saveFilter()
}

function setTopN(n) { topN.value = n; saveFilter() }
function setRange(n) {
  if (rangeDays.value === n) return
  rangeDays.value = n
  saveFilter()
  loadSite()
}

/* 查询天数：'全部' 用后端上限 30 天 */
function daysParam() {
  return Math.min(Number(rangeDays.value) || 7, 30)
}
function toggleFocus(name) { focusSite.value = focusSite.value === name ? '' : name }

const week = computed(() => buildWeek(weekRaw.value || {}))

/* 做种分布：散点图 —— 横轴做种人数、纵轴单种体积(GB)
   数据源用 siteRows（与饼图/折线图同源，走 ptCache 快照，重挂不会空）*/
const seedScatter = computed(() => {
  const rows = (siteRows.value || [])
    .filter((s) => !selectedSites.value.length || selectedSites.value.includes(s.name))
    .map((s) => {
      const pts = []
      for (const pair of s.seeding_info || []) {
        const seeders = Number(pair?.[0]) || 0
        const gb = (Number(pair?.[1]) || 0) / 1073741824
        if (gb > 0) pts.push([seeders, gb])
      }
      return { name: s.name, color: dlColor(s.name), pts }
    })
    .filter((s) => s.pts.length)
    .sort((a, b) => b.pts.length - a.pts.length)
    .slice(0, Math.max(Number(topN.value) || 10, 1))
  if (!rows.length) return { sites: [], labels: [], hasData: false, xTicks: [], yTicks: [], total: 0, xMax: 0 }
  let xMax = 1
  let yMax = 0
  let total = 0
  rows.forEach((s) => {
    total += s.pts.length
    s.pts.forEach((p) => { xMax = Math.max(xMax, p[0]); yMax = Math.max(yMax, p[1]) })
  })
  const sc = axisScale(yMax)
  const top = sc.top || 1
  const yOf = (v) => CHART_H - CHART_PAD - (v / top) * (CHART_H - CHART_PAD * 2)
  const xOf = (v) => (v / xMax) * CHART_W
  const sites = rows.map((s) => ({
    name: s.name,
    color: s.color,
    dots: s.pts.map((p) => ({ x: xOf(p[0]).toFixed(1), y: yOf(p[1]).toFixed(1) })),
  }))
  // 左侧站点名：取该站点体积最大那个点的纵向位置
  const labels = spreadLabels(
    rows
      .map((s) => ({ name: s.name, color: s.color, maxGb: s.pts.reduce((mx, p) => Math.max(mx, p[1]), 0) }))
      .sort((a, b) => b.maxGb - a.maxGb)
  )
  const yTicks = sc.list.map((v) => ({ v, y: yOf(v).toFixed(1), pct: (yOf(v) / CHART_H) * 100 })).reverse()
  const xTicks = Array.from({ length: AXIS_MIN_TICKS }, (_, i) => {
    const v = Math.round((xMax / (AXIS_MIN_TICKS - 1)) * i)
    return { v, pct: ((xOf(v) / CHART_W) * 100).toFixed(2) }
  })
  return { sites, labels, hasData: true, xTicks, yTicks, total, xMax }
})

/* 历史流量：每站点一条彩色曲线（实线上传/虚线下载），纵轴 GB
   数据源 weekRaw（与折线图同源，走 ptCache 快照）
   横轴 days 始终取完整区间，独立计算，不随站点筛选 / 前 N 变化 */
const historyChart = computed(() => {
  const w = weekRaw.value || {}
  const days = (w.days || []).slice()
  const n = days.length
  if (!n) return { days: [], lines: [], labels: [], yTicks: [], xTicks: [], hasData: false }
  const rows = (w.sites || [])
    .filter((s) => !selectedSites.value.length || selectedSites.value.includes(s.name))
    .map((s) => {
      let u = 0
      let d = 0
      const up = []
      const down = []
      for (let i = 0; i < n; i++) {
        u += Number(s.up?.[i] || 0)
        d += Number(s.down?.[i] || 0)
        up.push(Number(u.toFixed(2)))
        down.push(Number(d.toFixed(2)))
      }
      return { name: s.name, color: dlColor(s.name), up, down }
    })
    .filter((s) => s.up.some((v) => v > 0) || s.down.some((v) => v > 0))
    .sort((a, b) => (b.up[n - 1] + b.down[n - 1]) - (a.up[n - 1] + a.down[n - 1]))
    .slice(0, Math.max(Number(topN.value) || 10, 1))
  if (!rows.length) return { days, lines: [], labels: [], yTicks: [], xTicks: [], hasData: false }
  let maxV = 0
  rows.forEach((s) => { maxV = Math.max(maxV, s.up[n - 1], s.down[n - 1]) })
  const sc = axisScale(maxV)
  const top = sc.top || 1
  const yOf = (v) => CHART_H - CHART_PAD - (v / top) * (CHART_H - CHART_PAD * 2)
  const xOf = (i) => (n <= 1 ? CHART_W / 2 : (i / (n - 1)) * CHART_W)
  const toPath = (arr) => arr.map((v, i) => `${i ? 'L' : 'M'}${xOf(i).toFixed(1)} ${yOf(v).toFixed(1)}`).join(' ')
  const lines = []
  rows.forEach((s) => {
    lines.push({ key: s.name + ':up', color: s.color, dash: '', path: toPath(s.up) })
    lines.push({ key: s.name + ':down', color: s.color, dash: '3 2', path: toPath(s.down) })
  })
  const yTicks = sc.list.map((v) => ({ v, y: yOf(v).toFixed(1), pct: (yOf(v) / CHART_H) * 100 })).reverse()
  // 左侧站点名：取上传曲线末端位置（与实线终点对齐）
  const labels = spreadLabels(rows.map((s) => ({ name: s.name, color: s.color })))
  const step = Math.max(Math.round((n - 1) / (AXIS_MIN_TICKS - 1)), 1)
  const xTicks = []
  for (let i = 0; i < n; i += step) xTicks.push({ label: days[i], pct: ((xOf(i) / CHART_W) * 100).toFixed(2) })
  if (xTicks.length && xTicks[xTicks.length - 1].label !== days[n - 1]) {
    xTicks.push({ label: days[n - 1], pct: '100.00' })
  }
  return { days, lines, labels, yTicks, xTicks, hasData: true }
})

const ptdMap = ref({})          // PT 数据统计插件增强（预估时魔 / 做种积分），未装则为空
/* 滚动位置保持：刷新/重挂载后回到原位置 */
const SCROLL_KEY = 'dm_dash_scroll_v1'
let savedScroll = 0
try { savedScroll = Number(localStorage.getItem(SCROLL_KEY) || 0) || 0 } catch { savedScroll = 0 }
function onPanelScroll(e) {
  savedScroll = e?.target?.scrollTop || 0
  try { localStorage.setItem(SCROLL_KEY, String(savedScroll)) } catch { /* 忽略 */ }
}
async function restoreScroll() {
  await nextTick()
  if (panelRef.value && savedScroll > 0) panelRef.value.scrollTop = savedScroll
}

/* 三个板块高度统一：以「流量分布」的自然高度为基准，避免切换时页面跳动 */
const panelRef = ref(null)
const panelH = ref(0)
let panelRO = null
function measurePanel() {
  if (!panelRef.value) return
  const h = panelRef.value.offsetHeight || 0
  if (h > panelH.value) panelH.value = h
}
// 站点数据刷新完成后恢复滚动位置
watch(siteRows, async () => { await restoreScroll() })

// 切到流量分布后再量一次（站点数据异步加载完高度才稳定）
watch(innerTab, async (v) => {
  if (v !== 'traffic') return
  await nextTick()
  setTimeout(measurePanel, 1200)
  setTimeout(measurePanel, 2600)
})
let siteTimer = null

function savePtCache() {
  try {
    if (!siteRows.value.length) return
    localStorage.setItem(PT_CACHE_KEY, JSON.stringify({
      summary: siteSummary.value, sites: siteRows.value,
      weekRaw: weekRaw.value, updated: siteUpdated.value, lastOkTs: ptLastOkTs.value,
      seedScatter: seedRaw.value, history: historyRaw.value,
    }))
  } catch { /* 容量不足忽略 */ }
}




/* 站点卡片取值：无有效数值统一显示 '/' */
function valSize(v) {
  const n = Number(v)
  if (!Number.isFinite(n) || n <= 0) return '/'
  if (n >= 1099511627776) return (n / 1099511627776).toFixed(2) + ' TB'
  if (n >= 1073741824) return (n / 1073741824).toFixed(2) + ' GB'
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB'
  return (n / 1024).toFixed(0) + ' KB'
}
function valNum(v, digits) {
  const n = Number(v)
  if (!Number.isFinite(n)) return '/'
  return digits === undefined ? String(n) : n.toFixed(digits)
}
function valSeeding(v) {
  const n = Number(v)
  if (!Number.isFinite(n) || n < 0) return '/'
  return String(n)
}
/* 分享率着色：<1 橙黄 / >10 绿 / 其余白，均加粗 */
function ratioTone(r) {
  const n = Number(r)
  if (!Number.isFinite(n)) return ''
  if (n < 1) return 'is-warn'
  if (n > 10) return 'is-good'
  return 'is-plain'
}

function fmtSize(v) {
  const n = Number(v || 0)
  if (!n) return '0 GB'
  if (n >= 1099511627776) return (n / 1099511627776).toFixed(2) + ' TB'
  if (n >= 1073741824) return (n / 1073741824).toFixed(2) + ' GB'
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB'
  return n + ' B'
}

function fmtNum(v) {
  const n = Number(v || 0)
  if (!n) return '0'
  return n >= 10000 ? (n / 10000).toFixed(1) + '万' : n.toFixed(n >= 100 ? 0 : 1)
}

/* 8 个数据版块 */
const siteCards = computed(() => {
  const s = siteSummary.value || {}
  return [
    { label: '上传总量', value: fmtSize(s.up) },
    { label: '下载总量', value: fmtSize(s.down) },
    { label: '今日上传', value: fmtSize(s.today_up) },
    { label: '今日下载', value: fmtSize(s.today_down) },
    { label: '总做种数', value: s.seeding == null ? '—' : s.seeding },
    { label: '总做种体积', value: fmtSize(s.seeding_size) },
    { label: '站点数量', value: s.sites == null ? '—' : s.sites },
    { label: '平均分享率', value: s.ratio == null ? '—' : Number(s.ratio).toFixed(2) },
  ]
})

/* ---------- 数据统计：8 指标 + 日期条 + 站点/粒度 + 折线图 + 周期明细 ---------- */
const STAT_PW = 1000               // 折线图 viewBox 宽
const STAT_PH = 260                // 折线图 viewBox 高
const STAT_PAD = 20                // 上下留白
const statGran = ref('day')        // day | week | month
const statSelSite = ref(null)      // null = 全部站点
const statSelIdx = ref(0)          // 日期条选中项索引（0 = 最新）

const yearNow = new Date().getFullYear()
function shortDate(md) {
  /* "12/02" -> "12.2"：横轴标签简化成 月.日 */
  const t = String(md || '')
  const mm = t.slice(0, 2)
  const dd = Number(t.slice(3))
  return (mm && Number.isFinite(dd)) ? `${mm}.${dd}` : t
}
function fullDate(md) {
  const parts = String(md || '').split('/')
  if (parts.length !== 2) return String(md || '')
  return `${yearNow}-${String(parts[0]).padStart(2, '0')}-${String(parts[1]).padStart(2, '0')}`
}
const historyDaysAll = computed(() => historyRaw.value?.days || [])

/* 8 个指标：由「流量分布」迁移过来 */
/* 把 "503.34 GB" 拆成 { num:'503.34', unit:'GB' }；无单位时 unit 为空 */
function splitUnit(raw) {
  const txt = String(raw == null ? '' : raw).trim()
  if (!txt) return { num: '—', unit: '' }
  const m = txt.match(/^(-?[\d.]+)\s*(.*)$/)
  if (!m) return { num: txt, unit: '' }
  return { num: m[1], unit: (m[2] || '').trim() }
}
const statCards = computed(() => {
  const s = siteSummary.value || {}
  const items = [
    // 第一行：上传总量 / 下载总量 / 今日上传 / 今日下载
    { label: '上传总量', value: fmtSize(s.up), tone: 'up' },
    { label: '下载总量', value: fmtSize(s.down), tone: 'down' },
    { label: '今日上传', value: fmtSize(s.today_up), tone: 'up' },
    { label: '今日下载', value: fmtSize(s.today_down), tone: 'down' },
    // 第二行：做种数量 / 做种体积 / 平均分享率 / 站点数量
    { label: '做种数量', value: s.seeding == null ? '—' : fmtNum(s.seeding), tone: '' },
    { label: '做种体积', value: fmtSize(s.seeding_size), tone: '' },
    { label: '平均分享率', value: s.ratio == null ? '—' : Number(s.ratio).toFixed(2), tone: '' },
    { label: '站点数量', value: s.sites == null ? '—' : String(Math.round(Number(s.sites))), tone: '' },
  ]
  return items.map((it) => {
    const { num, unit } = splitUnit(it.value)
    return { ...it, num, unit }
  })
})

/* 日期条：日=逐天（新→旧）；周=每 7 天一段；月=逐月。左侧恒为最新 */
const statPeriods = computed(() => {
  const days = historyDaysAll.value
  if (!days.length) return []
  const out = []
  if (statGran.value === 'day') {
    for (let i = days.length - 1; i >= 0; i--) out.push({ key: `d${i}`, label: fullDate(days[i]), idx: i, end: i })
  } else if (statGran.value === 'week') {
    for (let end = days.length - 1; end >= 0; end -= 7) {
      const start = Math.max(0, end - 6)
      out.push({ key: `w${end}`, label: `${fullDate(days[start])} ~ ${fullDate(days[end])}`, idx: end, end })
    }
  } else {
    const seen = new Set()
    for (let i = days.length - 1; i >= 0; i--) {
      const mon = String(days[i]).slice(0, 2)
      if (seen.has(mon)) continue
      seen.add(mon)
      out.push({ key: `m${mon}`, label: `${yearNow}-${String(mon).padStart(2, '0')}`, idx: i, end: i })
    }
  }
  return out
})
const statCur = computed(() => statPeriods.value[statSelIdx.value] || statPeriods.value[0] || null)

/* 当前周期的数据区间 [start, end]，用于算周期增量与折线取点 */
const statRange = computed(() => {
  const cur = statCur.value
  if (!cur) return { start: 0, end: 0 }
  if (statGran.value === 'day') return { start: cur.end, end: cur.end }
  if (statGran.value === 'week') return { start: Math.max(0, cur.end - 6), end: cur.end }
  const days = historyDaysAll.value
  const mon = String(days[cur.end] || '').slice(0, 2)
  let start = cur.end
  while (start > 0 && String(days[start - 1] || '').slice(0, 2) === mon) start--
  return { start, end: cur.end }
})

/* 站点下拉选项 */
const statSiteOptions = computed(() => [
  { title: '全部站点', value: '__all__' },
  ...(siteRows.value || []).map(r => ({ title: r.name, value: r.name })),
])
const statSiteModel = computed({
  get: () => statSelSite.value === null ? '__all__' : statSelSite.value,
  set: (v) => { statSelSite.value = v === '__all__' ? null : v },
})

/* 小时流量（仅「日」粒度用）：来自插件本地采样接口 /hourly */
const hourlyRaw = ref(null)
const hourlyKey = ref('')
async function loadHourly(day, siteName) {
  if (!day) return
  const row = siteName ? (siteRows.value || []).find(r => r.name === siteName) : null
  const domain = row ? (row.domain || '') : ''
  const key = `${day}|${domain}`
  if (hourlyKey.value === key) return
  try {
    const headers = {}
    const tok = getToken()
    if (tok) headers.Authorization = `Bearer ${tok}`
    const qs = `day=${encodeURIComponent(day)}${domain ? `&site=${encodeURIComponent(domain)}` : ''}`
    const res = await fetch(`${API}${props.pluginId || 'DownloadMonitor'}/hourly?${qs}`,
      { headers, credentials: 'same-origin' })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    /* 失败或空返回一律保留上次曲线：清空会让图表瞬间变「暂无该周期数据」，
       高度从 252px 塌成一行字，整页内容跟着上下跳 */
    if (data && data.success !== false && (data.hours || []).length) {
      hourlyRaw.value = data
      hourlyKey.value = key
    }
  } catch {
    /* 静默：保留上一次结果 */
  }
}

/* 平滑曲线（Catmull-Rom → 三次贝塞尔）
   ⚠ 统计区块自带一份实现：下方「历史流量」computed 内的 smoothPath 是局部变量，
   作用域不覆盖这里，之前直接调用它导致周/月粒度 ReferenceError → 整张仪表盘消失 */
function statSmooth(pts) {
  if (!pts.length) return ''
  if (pts.length === 1) return `M ${pts[0].x} ${pts[0].y}`
  const t = 0.18
  const clamp = (v) => Math.min(STAT_PH - STAT_PAD, Math.max(STAT_PAD, v))
  let d = `M ${pts[0].x.toFixed(2)} ${pts[0].y.toFixed(2)}`
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] || pts[i]
    const p1 = pts[i]
    const p2 = pts[i + 1]
    const p3 = pts[i + 2] || p2
    const c1x = p1.x + (p2.x - p0.x) * t, c1y = clamp(p1.y + (p2.y - p0.y) * t)
    const c2x = p2.x - (p3.x - p1.x) * t, c2y = clamp(p2.y - (p3.y - p1.y) * t)
    d += ` C ${c1x.toFixed(2)} ${c1y.toFixed(2)}, ${c2x.toFixed(2)} ${c2y.toFixed(2)}, ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`
  }
  return d
}

/* 折线图：日=24 小时（本地采样），周/月=按日期 */
function statPath(vals, peak) {
  if (!vals.length) return ''
  const pts = vals.map((v, i) => ({
    x: vals.length > 1 ? (i / (vals.length - 1)) * STAT_PW : STAT_PW / 2,
    y: STAT_PH - STAT_PAD - (v / peak) * (STAT_PH - STAT_PAD * 2),
  }))
  return statSmooth(pts)
}
function statTicks(keys) {
  if (!keys.length) return []
  if (keys.length <= 8) {
    return keys.map((k, i) => ({ label: k, x: keys.length > 1 ? (i / (keys.length - 1)) * STAT_PW : STAT_PW / 2 }))
  }
  return Array.from({ length: 6 }, (_, i) => {
    const idx = Math.round((i * (keys.length - 1)) / 5)
    return { label: keys[idx], x: (idx / (keys.length - 1)) * STAT_PW }
  })
}

const statChart = computed(() => {
  /* Y 轴刻度：与流量分布折线图同一套 axisScale + 同样的 y 映射 */
  const axisOf = (vals, n) => {
    const sc = axisScale(Math.max(0, ...vals), n)
    /* 等分整幅高度：去掉上下 PAD，刻度线正好把绘图区切成 sc.list.length 个等高格子，
       否则首末格只有 PAD 高、中间格 44px 高，方框大小不一致 */
    const yOf = (v) => STAT_PH - (v / sc.top) * STAT_PH
    const list = sc.list.map(v => ({ v, y: yOf(v).toFixed(1), pct: (yOf(v) / STAT_PH) * 100 })).reverse()
    return { top: sc.top, list }
  }
  /* 日粒度：24 个小时点 */
  if (statGran.value === 'day') {
    const hrs = hourlyRaw.value?.hours || []
    const up = hrs.map(h => Number(h.up) || 0)
    const down = hrs.map(h => Number(h.down) || 0)
    const keys = hrs.map(h => String(h.hour || '').slice(0, 2))
    const ticks = statTicks(keys)
    /* 纵轴刻度数 = 横轴标签数 → 网格呈方阵，每个背景方框等宽等高 */
    const sc = axisOf([...up, ...down], ticks.length)
    const peak = sc.top                       /* 曲线与刻度同基准 */
    const hasData = up.some(v => v > 0) || down.some(v => v > 0)
    const used = String(hourlyRaw.value?.day || '')
    return {
      upPath: statPath(up, peak), downPath: statPath(down, peak),
      ticks, axis: sc.list, peak, hasData,
      xUnit: 'GB/小时',
      dataDay: used ? used.slice(5).replace('-', '/') : '',
      fallback: !!hourlyRaw.value?.fallback,
    }
  }
  /* 周 / 月：沿用按天的历史序列 */
  const raw = historyRaw.value || {}
  const { start, end } = statRange.value
  let upSrc, downSrc
  if (statSelSite.value === null) {
    upSrc = raw.up || []
    downSrc = raw.down || []
  } else {
    const row = (raw.sites || []).find(x => x.name === statSelSite.value)
    upSrc = row?.up || []
    downSrc = row?.down || []
  }
  const up = upSrc.slice(start, end + 1).map(v => Number(v) || 0)
  const down = downSrc.slice(start, end + 1).map(v => Number(v) || 0)
  const keys = historyDaysAll.value.slice(start, end + 1).map(shortDate)   /* 横轴简化成 月.日 */
  const ticks = statTicks(keys)
  const sc = axisOf([...up, ...down], ticks.length)
  const peak = sc.top
  return {
    upPath: statPath(up, peak), downPath: statPath(down, peak),
    ticks, axis: sc.list, peak, hasData: up.length > 0,
    xUnit: 'GB/日期',
  }
})
const statChartTitle = computed(() => {
  const who = statSelSite.value || '全部站点'
  const unit = statGran.value === 'day' ? '每小时' : statGran.value === 'week' ? '每周' : '每月'
  return `${who}·${unit}流量`
})

/* 周期明细表：累计数据 / 周期增量 / 分享率 / 魔力 / 做种数 / 做种体积 */
function statDeltaAt(arr, start, end) {
  if (!arr || !arr.length) return 0
  const cur = Number(arr[end]) || 0
  // 周期首日没有前值，用周期内第一天的值做基准，避免把历史累计当增量
  const base = start > 0 ? (Number(arr[start - 1]) || 0) : (Number(arr[0]) || 0)
  return Math.max(0, cur - base)
}
const statDetail = computed(() => {
  const raw = historyRaw.value || {}
  const { start, end } = statRange.value
  let rows = siteRows.value || []
  if (statSelSite.value !== null) rows = rows.filter(r => r.name === statSelSite.value)
  return rows.map(r => {
    const hist = (raw.sites || []).find(x => x.name === r.name)
    return {
      name: r.name,
      domain: r.domain || '',
      total: Number(r.up) || 0,
      incUp: hist ? statDeltaAt(hist.up, start, end) : 0,
      incDown: hist ? statDeltaAt(hist.down, start, end) : 0,
      ratio: r.ratio,
      bonus: r.bonus,
      seeding: r.seeding,
      seedingSize: r.seeding_size,
    }
  }).sort((a, b) => b.total - a.total)
})

/* 粒度/周期/站点变化时，日模式拉取小时数据 */
watch([statGran, statSelIdx, statSelSite, statPeriods], () => {
  if (statGran.value === 'day' && statCur.value) {
    loadHourly(statCur.value.label, statSelSite.value)
  }
}, { immediate: true })

/* 三层圆环：外环=上传占比、中环=下载占比、内圈=数值
   - 颜色统一取 dlColor(站点名)，与站点明细圆点、折线图线色完全一致
   - 超过 6 站的尾部合并为「其他 N 站」；某方向全为 0 时该环画灰色底环 */
const RING_UP_R = 60
const RING_DOWN_R = 45             // 与外环间隙 1.5 单位（≈2px），原 43.5
const TOP_SLOTS = 10               // 折线标签槽位数：不足 10 站时只留空下方
const RING_GAP_DEG = 1.2          // 扇区之间的缝隙

function ringSegments(field, radius) {
  const rows = (siteRows.value || [])
    .filter(r => Number(r[field] || 0) > 0)
    .sort((a, b) => Number(b[field]) - Number(a[field]))
  const total = rows.reduce((sum, r) => sum + Number(r[field] || 0), 0)
  const circumference = 2 * Math.PI * radius
  if (!total) {
    return [{ key: 'zero', color: 'rgba(var(--v-theme-on-surface), .16)', dash: `${circumference} 0`, offset: '0' }]
  }
  const grouped = []
  rows.slice(0, 6).forEach(r => grouped.push({ key: r.domain || r.name, color: dlColor(r.name), value: Number(r[field]) }))
  const tail = rows.slice(6)
  if (tail.length) {
    grouped.push({ key: 'rest', color: 'rgba(150, 150, 160, .55)', value: tail.reduce((sum, r) => sum + Number(r[field] || 0), 0) })
  }
  const gap = (RING_GAP_DEG / 360) * circumference
  let cursor = 0
  return grouped.map(seg => {
    const fraction = seg.value / total
    const length = Math.max(fraction * circumference - gap, 0.6)
    const item = {
      key: seg.key,
      color: seg.color,
      dash: `${length.toFixed(2)} ${(circumference - length).toFixed(2)}`,
      offset: (-cursor * circumference).toFixed(2),
    }
    cursor += fraction
    return item
  })
}

const donut = computed(() => ({
  up: ringSegments('today_up', RING_UP_R),
  down: ringSegments('today_down', RING_DOWN_R),
}))

/* 筛选 chips：折线序列里出现过的全部站点 */
const siteChips = computed(() => {
  const rows = weekRaw.value?.sites || []
  return rows
    .map(s => ({
      name: s.name,
      head: String(s.name || '').slice(0, 3),
      tail: String(s.name || '').length > 4 ? String(s.name).slice(3, 4) : '',
      color: dlColor(s.name),
      total: (s.up || []).reduce((a, b) => a + Number(b || 0), 0) + (s.down || []).reduce((a, b) => a + Number(b || 0), 0),
    }))
    .sort((a, b) => b.total - a.total)
})

/* 折线图纵轴刻度：峰值 / 中值 / 0，参考「纵轴从 0 到该方向 7 日峰值」 */
/* 纵轴刻度：5、10、15、20、25… 逐档增到当前最高值；档位太多时步长放大到好数字（5/10/25/50/100） */
/* ── 图表统一几何参数：坐标类图表共用，新增图表直接引用这组，不要另写数字 ──
   CHART_H 绘图区高度（原 144，+1/2 → 216）｜CHART_W viewBox 宽｜CHART_PAD 上下内边距
   AXIS_MIN_TICKS 纵轴刻度最少 5 档｜CHART_PAD_LEFT 左侧纵轴留白（配 .dm-pt__chart）*/
const CHART_H = 216
const CHART_W = 214
const CHART_PAD = 4
const AXIS_MIN_TICKS = 6
const CHART_PAD_LEFT = 48

/* 站点标签纵向去重叠：按 pct 排序后保证最小间距，避免多站点挤在一起 */
/* 左侧站点标签：与折线图完全一致的等距槽位排布（自上而下均匀，与数据点位置无关） */
function spreadLabels(items) {
  const TOP_PCT = 7                                  // 顶部留白（同折线图）
  const STEP_PCT = (100 - TOP_PCT * 2) / (10 - 1)    // 固定槽距：按满 10 站计
  return [...items].map((item, index) => ({
    name: item.name,
    color: item.color,
    pct: TOP_PCT + index * STEP_PCT,
    head: String(item.name || '').slice(0, 3),
    tail: String(item.name || '').length > 4 ? String(item.name).slice(3, 4) : '',
  }))
}

function axisScale(max, targetN) {
  const m = Math.max(0, Number(max || 0))
  if (!targetN) {
    /* 旧行为（流量分布图沿用）：步长取整档，刻度数封顶 AXIS_MIN_TICKS-1 */
    const steps = [1, 2, 5, 10, 25, 50, 100, 200, 500, 1000]
    let step = steps[steps.length - 1]
    for (const st of steps) { if (Math.ceil(m / st) <= AXIS_MIN_TICKS) { step = st; break } }
    const n2 = Math.min(Math.max(1, Math.ceil(m / step)), AXIS_MIN_TICKS - 1)
    return { top: step * n2, list: Array.from({ length: n2 }, (_, i) => (i + 1) * step) }
  }
  /* 指定刻度数：按 1/1.5/2/2.5/3/4/5/6/8/10 ×10^k 选最小够用的步长，
     正好切成 targetN 个等高格子，顶值也不会远离实际峰值 */
  const want = Math.max(2, Math.round(Number(targetN)))
  if (m <= 0) return { top: want, list: Array.from({ length: want }, (_, i) => i + 1) }
  const raw = m / want
  const mag = Math.pow(10, Math.floor(Math.log10(raw)))
  let step = mag * 10
  for (const k of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) { if (mag * k >= raw) { step = mag * k; break } }
  const list = Array.from({ length: want }, (_, i) => Math.round((i + 1) * step * 100) / 100)
  return { top: list[list.length - 1], list }
}

/* 饼心数值：数字粗体加大，GB 小号灰色 */
function toGb(bytes) {
  const n = Number(bytes || 0) / 1073741824
  if (!n) return '0'
  return n >= 100 ? n.toFixed(0) : n.toFixed(2)
}
const pieUpNum = computed(() => toGb(siteSummary.value.today_up))
const pieDownNum = computed(() => toGb(siteSummary.value.today_down))

/* 圆环右侧 TOP6：站点名 + 今日上传/下载（GB），色点与环上扇区同色 */
const top6 = computed(() => {
  const rows = [...(siteRows.value || [])]
    .filter(r => Number(r.today_up || 0) + Number(r.today_down || 0) > 0)
    .sort((a, b) => (Number(b.today_up) + Number(b.today_down)) - (Number(a.today_up) + Number(a.today_down)))
    .slice(0, 6)
  return rows.map(r => ({ ...r, color: dlColor(r.name) }))
})

/* 折线图：每个站点一条线，纵轴 0 → 该方向所有站点 7 日峰值；线色 = 站点名前的圆点色 */
function buildWeek(src) {
  const days = src.days || []
  const perSite = src.sites || []
  const W = CHART_W, H = CHART_H, pad = CHART_PAD   // 与其它坐标类图表统一高度
  const peak = (field) => Math.max(0, ...perSite.flatMap(s => (s[field] || []).map(Number)))
  const maxUp = peak('up')
  const maxDown = peak('down')
  const upScale = axisScale(maxUp)
  const downScale = axisScale(maxDown)
  // 纵轴刻度（自顶向下：最高刻度在前），y/pct 供刻度列与网格线共用
  const axisOf = (sc) => sc.list.map(v => {
    const y = H - pad - (v / sc.top) * (H - pad * 2)
    return { v, y, pct: (y / H) * 100 }
  }).reverse()
  // 平滑曲线（Catmull-Rom → 三次贝塞尔），转接处带弧度
  const smoothPath = (pts) => {
    if (!pts.length) return ''
    if (pts.length === 1) return `M ${pts[0].x} ${pts[0].y}`
    const t = 0.18                     // 曲率（退回上一版：0.09 效果不理想）
    let d = `M ${pts[0].x.toFixed(2)} ${pts[0].y.toFixed(2)}`
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[i - 1] || pts[i]
      const p1 = pts[i]
      const p2 = pts[i + 1]
      const p3 = pts[i + 2] || p2
      const clamp = (v) => Math.min(H - pad, Math.max(pad, v))
      const c1x = p1.x + (p2.x - p0.x) * t, c1y = clamp(p1.y + (p2.y - p0.y) * t)
      const c2x = p2.x - (p3.x - p1.x) * t, c2y = clamp(p2.y - (p3.y - p1.y) * t)
      d += ` C ${c1x.toFixed(2)} ${c1y.toFixed(2)}, ${c2x.toFixed(2)} ${c2y.toFixed(2)}, ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`
    }
    return d
  }

  const lines = (field, max) => perSite
    .filter(s => (s[field] || []).some(v => Number(v) > 0))
    // C 站点多选：选中集合为空 = 全部
    .filter(s => !selectedSites.value.length || selectedSites.value.includes(s.name))
    .map(s => ({ s, total: (s[field] || []).reduce((sum, v) => sum + Number(v || 0), 0) }))
    .sort((a, b) => b.total - a.total)
    // B TOP N
    .slice(0, Math.max(Number(topN.value) || 10, 1))
    .map(({ s }) => {
      const values = (s[field] || []).map(v => Number(v || 0))
      const pts = values.map((v, i) => ({
        x: days.length > 1 ? (i / (days.length - 1)) * W : 0,
        y: H - pad - (max > 0 ? (v / max) * (H - pad * 2) : 0),
      }))
      const lastY = pts.length ? pts[pts.length - 1].y : H - pad
      // A 点击高亮：有焦点站时其余淡出
      const dim = Boolean(focusSite.value) && focusSite.value !== s.name
      return { name: s.name, color: dlColor(s.name), path: smoothPath(pts), lastY, dim }
    })

  // 标签列：自上而下均匀排列（第 1 个 = 流量最大，依次向下），与折线末端位置无关
  const labels = (field, max) => {
    const items = lines(field, max)     // 已按该方向 7 日累计降序
    const TOP_PCT = 7                   // 顶部留白
    // 槽距按「满 10 站」固定计算：不足 10 个时自上而下依次排列，只留空下方
    const STEP_PCT = (100 - TOP_PCT * 2) / (TOP_SLOTS - 1)
    return items.map((item, index) => {
      const chars = String(item.name || '')
      const pct = TOP_PCT + index * STEP_PCT
      return {
        name: item.name, color: item.color, dim: item.dim,
        head: chars.slice(0, 3), tail: chars.length > 4 ? chars.slice(3, 4) : '',
        pct,
      }
    })
  }

  // X 轴刻度：优先选「能被区间整除」的刻度数，让日期本身的间隔也均匀
  //   7 天 → 7 个（每天）、15 天 → 8 个（每 2 天）、30 天 → 6 个（每 6 天，近似）
  // 位置由 CSS grid 等分格决定，标签严格等距；这里再把「日期值间隔」也拉匀
  const total = days.length
  // 横轴固定 AXIS_MIN_TICKS(6) 档，与纵轴一致（六个维度数值）
  const tickCount = Math.max(2, Math.min(AXIS_MIN_TICKS, total))
  const tickIndexes = tickCount > 1
    ? Array.from({ length: tickCount }, (_, i) => Math.round((i * (total - 1)) / (tickCount - 1)))
    : (total ? [0] : [])
  const ticks = tickIndexes.map(i => ({ label: days[i], x: total > 1 ? (i / (total - 1)) * W : 0 }))

  return {
    days, ticks, maxUp, maxDown,
    upAxis: axisOf(upScale), downAxis: axisOf(downScale),
    upLines: lines('up', upScale.top), downLines: lines('down', downScale.top),
    upLabels: labels('up', upScale.top), downLabels: labels('down', downScale.top),
  }
}

function applyEnhance() {
  const map = ptdMap.value || {}
  siteRows.value = siteRows.value.map(r => ({ ...r, ...(map[r.name] || {}) }))
}

async function loadSite() {
  try {
    const headers = {}
    const tok = getToken()
    if (tok) headers.Authorization = `Bearer ${tok}`
    const res = await fetch(`${API}${props.pluginId || 'DownloadMonitor'}/site?days=${daysParam()}`,
      { headers, credentials: 'same-origin' })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const data = await res.json()
    if (!data || data.success === false) throw new Error(data?.message || '返回异常')
    // 空数据不清屏：保留上次结果，避免刷新瞬间「数据消失」
    if (!(data.sites || []).length && siteRows.value.length) {
      siteErr.value = '本次未取到站点数据，已保留上次结果'
      return
    }
    /* 刷新时任何空数据都不许清屏，否则 8 个指标卡 / 图表会闪空、页面上下跳 */
    const nextSummary = data.summary || {}
    if (Object.keys(nextSummary).length) siteSummary.value = nextSummary
    siteRows.value = (data.sites || []).map(r => ({ ...r, ...((ptdMap.value || {})[r.name] || {}) }))
    const nextWeek = data.week || null
    if (nextWeek && ((nextWeek.days || []).length || (nextWeek.sites || []).length)) weekRaw.value = nextWeek
    // 空数据不清屏：保留上一次结果，避免刷新瞬间图表消失
    const nextSeed = data.seed_scatter || []
    if (nextSeed.length || !(seedRaw.value || []).length) seedRaw.value = nextSeed
    const nextHist = data.history || null
    if (nextHist && (nextHist.days || []).length) historyRaw.value = nextHist
    siteUpdated.value = data.updated || ''
    siteErr.value = ''
    siteLoaded.value = true
    ptLastOkTs.value = Date.now()
    savePtCache()
  } catch (e) {
    siteErr.value = `站点数据读取失败：${e?.message || e}`
  }
}

/* PT 数据统计插件（可选增强）：提供「预估时魔 / 做种积分」，未装则静默跳过 */
async function loadEnhance() {
  try {
    const headers = {}
    const tok = getToken()
    if (tok) headers.Authorization = `Bearer ${tok}`
    const res = await fetch('/api/v1/plugin/PTDataStatistics/overview', { headers, credentials: 'same-origin' })
    if (!res.ok) return
    const data = await res.json()
    const map = {}
    ;(data.sites || []).forEach(s => {
      if (s && s.site_name) {
        map[s.site_name] = {
          seed_points: s.seeding_points == null ? null : s.seeding_points,
          est_hourly: s.estimated_bonus_hourly == null ? null : s.estimated_bonus_hourly,
        }
      }
    })
    ptdMap.value = map
    applyEnhance()
  } catch { /* 未安装 PT 数据统计插件：忽略 */ }
}

onMounted(() => {
  document.addEventListener('click', closeDropdowns)
})
onUnmounted(() => { document.removeEventListener('click', closeDropdowns) })

onMounted(async () => {
  restoreScroll()
  load()
  loadEnhance().then(loadSite)
  // 静默量一次「流量分布」高度作为三板块统一高度（同一轮渲染内切回，肉眼不可见）
  setTimeout(async () => {
    const prev = innerTab.value
    tabSilent = true
    innerTab.value = 'traffic'
    await nextTick()
    measurePanel()
    innerTab.value = prev
    await nextTick()
    tabSilent = false
    if (typeof ResizeObserver !== 'undefined' && panelRef.value) {
      panelRO = new ResizeObserver(() => measurePanel())
      panelRO.observe(panelRef.value)
    }
  }, 600)
  siteTimer = setInterval(() => { if (!document.hidden) loadSite() }, 60000)
  const sec = Math.max(Number(props.config?.refresh || 0), 15)
  timer = setInterval(() => {
    nowTs.value = Date.now()
    if (!document.hidden) load()
  }, sec * 1000)
})
onUnmounted(() => {
  if (timer) clearInterval(timer)
  if (siteTimer) clearInterval(siteTimer)
})
</script>

<style scoped>
.dm-dash {
  min-block-size: 0;
  block-size: 100%;                     /* 跟随仪表盘卡片高度 */
  --dm-gap: 12px;                       /* 各区块上下间距统一值（与 updated 下方间距一致） */
  --dm-radius: var(--app-surface-radius, 12px);
  --dm-line: rgba(var(--v-theme-on-surface), 0.09);
  container-type: inline-size;
  color: rgb(var(--v-theme-on-surface));
  font-size: 13px;
  min-inline-size: 0;
}

/* 外围带圆角的方框（纵向弹性布局，支持内部滚动） */
.dm-dash__surface {
  display: flex; flex-direction: column;
  min-block-size: 0;
  block-size: 100%;
  overflow: hidden;              /* tab 固定，只有下方 panel 滚动 */
  padding: 14px 16px 16px;
  border: var(--app-surface-border, 1px solid rgba(var(--v-theme-on-surface), 0.08));
  border-radius: var(--dm-radius);
  background: var(--app-grouped-list-background, rgb(var(--v-theme-surface)));
  overflow: clip;                 /* 兜底：内容再多也不会溢出到相邻插件（clip 无滚动条） */
}

/* 头部：网速块与标题首行同高 → 水平中线对齐 */
.dm-dash__head {
  display: flex; align-items: flex-start; justify-content: space-between; gap: 10px;
  flex: 0 0 auto;
  /* 标题上、下各一条分割线（参考流量分布页的分隔风格）*/
  margin-block: 6px;
  padding-block: 6px;
  border-block-start: 1px solid rgba(var(--v-theme-on-surface), .12);
  border-block-end: 1px solid rgba(var(--v-theme-on-surface), .12);
}
.dm-dash__head-copy { min-width: 0; }
.dm-dash__title { margin: 0; font-size: .95rem; font-weight: 700; line-height: 1.3; }
/* 副标题（Download Monitor）：与 updated 同款字体，左对齐标题 */
.dm-dash__subtitle { margin: 2px 0 0; color: rgba(var(--v-theme-on-surface), .6); font-size: .72rem; font-variant-numeric: tabular-nums; }

/* 右侧：网速在上、updated 在下（上下结构），整体靠右对齐 */
.dm-dash__right { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; margin-left: auto; flex: 0 0 auto; }
.dm-dash__speed { display: flex; align-items: center; gap: 12px; flex: 0 0 auto; height: calc(.95rem * 1.3); }
.dm-dash__updated { color: rgba(var(--v-theme-on-surface), .6); font-size: .72rem; font-variant-numeric: tabular-nums; white-space: nowrap; }
.dm-dash__spd { display: inline-flex; align-items: center; gap: 4px; font-size: .8rem; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; line-height: 1; }
.dm-dash__spd b { font-size: .78rem; font-weight: 700; }
.dm-dash__spd em { font-style: normal; font-size: .6rem; font-weight: 700; letter-spacing: .5px; opacity: .55; }
.dm-dash__spd.dl { color: #10b981; }
.dm-dash__spd.ul { color: #3b82f6; }

.dm-dash__notice {
  margin-bottom: var(--dm-gap); padding: 7px 10px; border-radius: 8px; font-size: .75rem; flex: 0 0 auto;
  color: #ef4444; background: rgba(239, 68, 68, .1); border: 1px solid rgba(239, 68, 68, .25);
}

/* 统计格：一行 4 个，数字在方框内水平+垂直居中 */
.dm-dash__metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; flex: 0 0 auto; }
.dm-dash__metric {
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 6px; min-inline-size: 0; padding: 10px 8px; text-align: center;
  border: 1px solid var(--dm-line); border-radius: 10px;
  background: rgba(var(--v-theme-primary), .04);
}
.dm-dash__metric-label { font-size: .72rem; color: rgba(var(--v-theme-on-surface), .65); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dm-dash__metric-value { font-size: 1.4rem; font-weight: 700; line-height: 1.2; font-variant-numeric: tabular-nums; }
.dm-dash__metric-value.green { color: #10b981; }   /* 下载中 → 绿 */
.dm-dash__metric-value.blue { color: #3b82f6; }    /* 做种/上传 → 蓝 */
.dm-dash__metric-value.grey { color: rgba(var(--v-theme-on-surface), .5); }

/* ③ 榜单区：固定高度 = 2 个分组标题 + 6 行任务（下载 3 + 上传 3）+ 留白，超出滑动，无任务时高度不变 */
.dm-dash__scroll {
  --dm-row-h: 22px;
  --dm-sub-h: 24px;
  flex: 1 1 auto;                       /* 撑满外框剩余高度，超出内部滚动 */
  block-size: auto;
  min-block-size: calc(var(--dm-sub-h) * 2 + var(--dm-row-h) * 6 + 26px);
  margin-top: var(--dm-gap);
  overflow-y: auto;
  overscroll-behavior: contain;
  padding-right: 4px;
  scrollbar-width: thin;
  scrollbar-color: rgba(var(--v-theme-on-surface), .3) transparent;
}
.dm-dash__scroll .dm-dash__list:first-child { margin-top: 0; padding-top: 0; border-top: 0; }
.dm-dash__scroll:focus { outline: none; }
.dm-dash__scroll::-webkit-scrollbar { width: 8px; height: 8px; }
.dm-dash__scroll::-webkit-scrollbar-track { background: transparent; }
.dm-dash__scroll::-webkit-scrollbar-thumb {
  background: rgba(var(--v-theme-on-surface), .26);
  border-radius: 8px;
  border: 2px solid transparent;
  background-clip: content-box;
}
.dm-dash__scroll::-webkit-scrollbar-thumb:hover { background: rgba(var(--v-theme-on-surface), .45); background-clip: content-box; }

/* 下载器明细表：名称列自适应，5 个数字列固定宽 → 数据绝对对齐 */
.dm-dash__dltable { margin-top: var(--dm-gap); }
.dm-dash__dlrow {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 62px 54px 54px 54px 54px;
  align-items: center; gap: 4px;
  padding: 5px 0; font-size: .74rem; font-variant-numeric: tabular-nums;
  border-bottom: 1px solid var(--dm-line);
}
.dm-dash__dlrow:last-child { border-bottom: 0; }
.dm-dash__dlrow--head { font-size: .7rem; font-weight: 600; color: rgba(var(--v-theme-on-surface), .6); }
.dm-dash__dlrow > span { text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dm-dash__dlrow > span:first-child { text-align: left; }
/* 下载器色标：小圆角矩形，明度与下载绿(#10b981)/上传蓝(#3b82f6)同档 */
.dm-dash__tag { display: inline-block; inline-size: 4px; block-size: 4px; border-radius: 2px; margin-right: 5px; vertical-align: middle; flex: 0 0 auto; }
.dm-dash__dlname { color: rgba(var(--v-theme-on-surface), .9); }
.dm-dash__dlname.bad { color: #ef4444; }

.dm-dash__list { margin-top: var(--dm-gap); padding-top: 10px; border-top: 1px solid var(--dm-line); }
.dm-dash__sub { display: flex; align-items: center; block-size: var(--dm-sub-h, 24px); margin: 0; font-size: .78rem; font-weight: 600; color: rgba(var(--v-theme-on-surface), .75);
  /* 标题下方分割线（与流量分布页标题风格一致）*/
  border-block-end: 1px solid rgba(var(--v-theme-on-surface), .12);
  padding-block-end: 4px; margin-block-end: 6px; }
.dm-dash__row { display: flex; align-items: center; gap: 8px; block-size: var(--dm-row-h, 22px); padding: 0; font-size: .74rem; }
.dm-dash__name { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dm-dash__pct { flex: 0 0 auto; width: 56px; text-align: right; font-variant-numeric: tabular-nums; color: rgba(var(--v-theme-on-surface), .7); }
.dm-dash__bar { flex: 0 0 64px; height: 5px; border-radius: 3px; background: rgba(var(--v-theme-on-surface), .12); overflow: hidden; }
.dm-dash__bar i { display: block; height: 100%; background: #10b981; border-radius: 3px; transition: width .4s, background-color .6s ease; }
.dm-dash__bar.up i { background: #3b82f6; }
.dm-dash__sp { flex: 0 0 auto; width: 68px; text-align: right; font-variant-numeric: tabular-nums; }
.dm-dash__sp.dl { color: #10b981; }
.dm-dash__sp.ul { color: #3b82f6; }
.dm-dash__empty { margin-top: 10px; font-size: .74rem; color: rgba(var(--v-theme-on-surface), .55); }

/* 窄卡片：只缩字号与内边距，仍然一行 4 个 */
@container (width < 420px) {
  .dm-dash__speed { gap: 8px; }
  .dm-dash__spd b, .dm-dash__spd em { display: none; }
  .dm-dash__metrics { gap: 6px; }
  .dm-dash__metric { padding: 8px 4px; }
  .dm-dash__metric-label { font-size: .64rem; }
  .dm-dash__metric-value { font-size: 1.1rem; }
  .dm-dash__dlrow { grid-template-columns: minmax(0, 1fr) 52px 46px 46px 46px 46px; font-size: .7rem; }
  .dm-dash__dlrow--head { font-size: .64rem; }
}
@container (width < 300px) {
  .dm-dash__head { flex-wrap: wrap; }
  .dm-dash__right { margin-left: 0; height: auto; flex-wrap: wrap; }
  .dm-dash__bar { display: none; }
  .dm-dash__metric-value { font-size: .95rem; }
  .dm-dash__metric-label { font-size: .6rem; }
  .dm-dash__dlrow { grid-template-columns: minmax(0, 1fr) 44px 38px 38px 38px 38px; font-size: .64rem; }
}

/* ================= PT 站点数据 区块 ================= */
/* Page 三 tab 模式下（无下载监控区），.dm-pt 是页面顶部第一个区块。
   .dm-head 的上间距是 6px，这里必须一致，否则流量/站点 tab 会多出 6px。
   （.dm-tabs 下方已有 14px margin） */
.dm-pt.is-top { margin-top: 6px; }
.dm-pt {
  margin-top: var(--dm-gap);
  /* 这条 border-top 就是「顶部分割线」；原来 padding-top 用的是 --dm-gap（约 14px），
     叠加 head 的 margin 后线到标题空隙过大。归零后贴近 head，与下载监控一致。 */
  padding-top: 0;
  border-top: 1px solid var(--dm-line);
  flex: 0 0 auto;
}
/* 站点数据单板块：整块 + 明细表撑满外框 */
/* 站点数据单板块：整块按内容自然增高（不再 flex 拉伸）。
   原因：sticky 的粘住范围受父容器高度限制——父容器若被 flex 压成「一屏高」，
   头部滚动一小段（约半屏）就会顶到父容器底边、停止跟随。
   改成 0 0 auto 后 .dm-pt 高度 = 全部内容高度，sticky 可全程冻结。 */
.dm-pt.is-fill { flex: 0 0 auto; display: flex; flex-direction: column; min-block-size: 0; }
.dm-pt.is-fill .dm-pt__table { flex: 0 0 auto; display: flex; flex-direction: column; min-block-size: 0; }
.dm-pt.is-fill .dm-pt__tbody { block-size: auto; flex: 0 0 auto; min-block-size: 160px; }
/* 三板块统一高度容器：纵向 flex，便于内部撑满 */
/* 三板块容器：高度由仪表盘外框（rows=20）决定，内容超出在内部滚动 */
.dm-panel {
  display: flex; flex-direction: column;
  flex: 1 1 auto; min-block-size: 0;
  overflow-y: auto; overscroll-behavior: contain;
  scrollbar-width: thin; scrollbar-color: rgba(var(--v-theme-on-surface), .28) transparent;
  padding-right: 2px;
}
.dm-panel > .dm-dash__surface { flex: 1 1 auto; min-block-size: 0; overflow: visible; }
.dm-pt__head {
  display: flex; align-items: flex-start; justify-content: space-between; gap: 10px;
  /* 上方那条线来自 tags/上一区块，此处不再自带 padding，否则线与标题之间空出 12px。
     间距对齐「下载监控」标题：线 → 标题 = 6px。 */
  margin-block-start: 6px;
  margin-block-end: 6px;
  padding-block-start: 0;
  padding-block-end: 6px;
  /* 标题下方不再画分割线（原先残留一条横线） */
  border-block-end: 0;
}
.dm-pt__title { font-size: .95rem; font-weight: 700; }
.dm-pt__updated { color: rgba(var(--v-theme-on-surface), .6); font-size: .72rem; font-variant-numeric: tabular-nums; white-space: nowrap; }

/* 8 个数据版块：一行 4 个 × 2 行 */
.dm-pt__grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin-bottom: var(--dm-gap); }
.dm-pt__cell {
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px;
  padding: 8px 6px; text-align: center; min-inline-size: 0;
  border: 1px solid var(--dm-line); border-radius: 10px;
  background: rgba(var(--v-theme-primary), .04);
}
.dm-pt__cell-label { font-size: .7rem; color: rgba(var(--v-theme-on-surface), .65); white-space: nowrap; }
.dm-pt__cell-value { font-size: .95rem; font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }

/* 图表并排容器（窄屏自动上下堆叠） */
/* 折线图筛选栏：站点多选 chips + TOP N + 时间范围 */
.dm-pt__filters { display: flex; flex-direction: column; align-items: center; gap: 6px; margin-bottom: 8px; }
/* ===== 筛选条：站点 / TOP / 日期，集中在下方，全部下拉 ===== */
.dm-pt__filterbar {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  margin-block-start: 6px;
  /* 需求：筛选框左右各留空 40px |留空40px|站点|TOP|日期|留空40px| */
  padding-inline: 40px;
  padding-block: 6px 2px;
  border-block-start: 1px solid rgba(var(--v-theme-on-surface), .14);
  background: rgb(var(--v-theme-surface));
}
.dm-pt__dd {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: .74rem;
  color: rgba(var(--v-theme-on-surface), .8);
  /* 三个下拉统一宽度，避免文字长短导致宽度不一 */
  flex: 0 0 116px;
  inline-size: 116px;
  min-inline-size: 0;
  max-inline-size: 116px;
}
.dm-pt__dd > summary {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  inline-size: 100%;
  box-sizing: border-box;
  min-inline-size: 0;
  justify-content: flex-start;
  list-style: none;
  cursor: pointer;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid rgba(var(--v-theme-on-surface), .22);
  background: rgba(var(--v-theme-on-surface), .04);
}
.dm-pt__dd > summary::-webkit-details-marker { display: none; }
.dm-pt__dd > summary::after { content: '▾'; font-size: .6rem; opacity: .7; margin-inline-start: auto; flex: 0 0 auto; }
.dm-pt__dd[open] > summary { background: rgba(var(--v-theme-primary), .16); border-color: rgba(var(--v-theme-primary), .5); color: rgb(var(--v-theme-primary)); }
.dm-pt__dd-key { opacity: .65; flex: 0 0 auto; white-space: nowrap; }
.dm-pt__dd-val {
  font-weight: 600;
  flex: 1 1 auto;
  min-inline-size: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: end;
}
.dm-pt__dd select {
  font: inherit;
  font-size: .74rem;
  padding: 3px 6px;
  border-radius: 999px;
  border: 1px solid rgba(var(--v-theme-on-surface), .22);
  background: rgba(var(--v-theme-on-surface), .04);
  color: inherit;
  cursor: pointer;
}
.dm-pt__dd select:focus { outline: none; border-color: rgba(var(--v-theme-primary), .5); }
/* 站点下拉面板：向上弹出，避免被 surface 的 overflow 裁切 */
.dm-pt__dd-menu {
  position: absolute;
  inset-block-end: calc(100% + 6px);
  inset-inline-start: 0;
  z-index: 40;
  min-inline-size: 168px;
  max-block-size: 216px;
  overflow-y: auto;
  padding: 4px;
  border-radius: 10px;
  border: 1px solid rgba(var(--v-theme-on-surface), .16);
  background: rgb(var(--v-theme-surface));
  box-shadow: 0 6px 20px rgba(0, 0, 0, .18);
}
.dm-pt__dd-all {
  display: block;
  inline-size: 100%;
  text-align: start;
  font: inherit;
  font-size: .72rem;
  padding: 4px 8px;
  margin-block-end: 2px;
  border: 0;
  border-radius: 6px;
  background: rgba(var(--v-theme-primary), .12);
  color: rgb(var(--v-theme-primary));
  cursor: pointer;
}
.dm-pt__dd-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 9px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: .72rem;
  text-align: start;
  cursor: pointer;
}
.dm-pt__dd-item:hover { background: rgba(var(--v-theme-on-surface), .06); }
/* 单选下拉里的当前项高亮（与站点 chips 选中态同色系）*/
.dm-pt__dd-item.is-on {
  background: rgba(var(--v-theme-primary), .16);
  color: rgb(var(--v-theme-primary));
  font-weight: 600;
}
/* TOP / 日期下拉：窄版菜单，按内容宽度 */
.dm-pt__dd-menu--pick { min-inline-size: 88px; max-block-size: none; }
.dm-pt__dd-item input { inline-size: 13px; block-size: 13px; accent-color: rgb(var(--v-theme-primary)); cursor: pointer; }
.dm-pt__dd-item i { inline-size: 8px; block-size: 8px; border-radius: 50%; flex: 0 0 auto; }
.dm-pt__dd-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dm-pt__chips { display: flex; flex-wrap: wrap; gap: 4px; justify-content: center; }
.dm-pt__chip {
  display: inline-flex; align-items: center; justify-content: center; gap: 1px;
  padding: 2px 6px; border-radius: 999px; cursor: pointer;
  font-size: .6rem; line-height: 1.3; font-family: inherit;
  color: rgba(var(--v-theme-on-surface), .72);
  border: 1px solid rgba(var(--v-theme-on-surface), .18);
  background: transparent; transition: background .15s ease, border-color .15s ease, color .15s ease;
}
.dm-pt__chip > i { inline-size: 5px; block-size: 5px; border-radius: 50%; flex: 0 0 auto; }
/* 标签文字固定 4 字符占位，不足 4 字也留白，内容居中 */
.dm-pt__lbl { display: inline-block; inline-size: 4em; text-align: center; white-space: nowrap; vertical-align: baseline; line-height: inherit; }
/* 折线图右侧名称区：起点对齐（左对齐），至少保留 4 字宽度 */
.dm-pt__tags .dm-pt__lbl { inline-size: auto; min-inline-size: 4em; text-align: left; }
/* 超过 4 个字符时：前 3 字正常，第 4 字从左向右渐隐
   注意：不能用 overflow:hidden，否则 inline-block 基线变成底边 → 字会上移 */
.dm-pt__fade {
  font-style: normal; display: inline-block;
  vertical-align: baseline; line-height: inherit;
  mask-image: linear-gradient(to right, rgba(0, 0, 0, 1) 0%, rgba(0, 0, 0, 0.06) 90%, rgba(0, 0, 0, 0) 100%);
  -webkit-mask-image: linear-gradient(to right, rgba(0, 0, 0, 1) 0%, rgba(0, 0, 0, 0.06) 90%, rgba(0, 0, 0, 0) 100%);
}
.dm-pt__chip:hover { border-color: rgba(var(--v-theme-on-surface), .38); }
.dm-pt__chip.is-on {
  background: rgba(var(--v-theme-primary), .14);
  border-color: rgba(var(--v-theme-primary), .55);
  color: rgb(var(--v-theme-primary));
}
/* 站点标签与 TOP/天数标签之间加分割线 */
.dm-pt__seg { display: flex; align-items: center; justify-content: center; gap: 4px; inline-size: 100%; border-block-start: 1px solid rgba(var(--v-theme-on-surface), .14); padding-block-start: 6px; }
/* 固定在面板底部：不随滚动条滚动 */
.dm-pt__seg--fixed {
  flex: 0 0 auto;
  margin-block-start: 6px;
  padding-block-end: 2px;
  background: rgb(var(--v-theme-surface));
}
.dm-pt__segbtn {
  inline-size: 46px; padding: 1px 0; border-radius: 6px; cursor: pointer;
  text-align: center; white-space: nowrap;
  font-size: .6rem; font-family: inherit; line-height: 1.5;
  color: rgba(var(--v-theme-on-surface), .62);
  border: 1px solid rgba(var(--v-theme-on-surface), .16);
  background: transparent; transition: all .15s ease;
}
.dm-pt__segbtn:hover { border-color: rgba(var(--v-theme-on-surface), .35); }
.dm-pt__segbtn.is-on {
  background: rgba(var(--v-theme-primary), .16);
  border-color: rgba(var(--v-theme-primary), .5);
  color: rgb(var(--v-theme-primary));
}
.dm-pt__segdiv { inline-size: 1px; block-size: 12px; margin-inline: 3px; background: rgba(var(--v-theme-on-surface), .18); }

.dm-pt__pair { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; margin-bottom: var(--dm-gap); }
.dm-pt__box { min-inline-size: 0; inline-size: 100%; display: flex; flex-direction: column; align-items: stretch; gap: 6px; }
.dm-pt__cap { align-self: stretch; margin-block-end: 6px; font-size: .72rem; color: rgba(var(--v-theme-on-surface), .7); font-variant-numeric: tabular-nums; }

/* 饼图：conic-gradient + 中心挖空 */
/* 今日站点流量占比：上下虚线包夹 + 居中标题 + 实线分隔 + 图表/站点数据 */
.dm-pt__block {
  border-block-start: 1px solid var(--dm-line);
  border-block-end: 1px solid var(--dm-line);
  padding-block: 10px;
  margin-bottom: var(--dm-gap);
}
.dm-pt__block-title { text-align: center; margin-block-end: 8px; font-size: .72rem; font-weight: 700; letter-spacing: .3px; color: rgba(var(--v-theme-on-surface), .78); }
.dm-pt__pies { display: flex; flex-wrap: nowrap; justify-content: center; align-items: center; gap: 12px; min-inline-size: 0; }
.dm-pt__pie-box { display: flex; flex-direction: column; align-items: center; gap: 4px; }

/* 三层圆环：外环 上传 / 中环 下载 / 内圈 数值 */
.dm-pt__donut { position: relative; inline-size: 138px; block-size: 138px; }
.dm-pt__donut-svg { inline-size: 100%; block-size: 100%; display: block; }
.dm-pt__ring { fill: none; stroke-width: 13; stroke-linecap: butt; transition: stroke-dasharray .3s ease; }
.dm-pt__donut-hole {
  position: absolute; inset: 0; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 3px; pointer-events: none;
}
.dm-pt__hole-row { display: inline-flex; align-items: baseline; gap: 3px; line-height: 1.1; }
.dm-pt__hole-row em { font-style: normal; font-size: .58rem; color: rgba(var(--v-theme-on-surface), .6); line-height: 1; }
/* 中心数值前缀：▲=上传（蓝）、▼=下载（绿），与圆环/折线同色系 */
.dm-pt__hole-row em.is-up { color: #3b82f6; font-size: .62rem; }
.dm-pt__hole-row em.is-down { color: #10b981; font-size: .62rem; }
.dm-pt__hole-row b { font-size: .86rem; font-weight: 800; font-variant-numeric: tabular-nums; }
.dm-pt__hole-row i { font-style: normal; font-size: .5rem; font-weight: 600; color: rgba(var(--v-theme-on-surface), .55); }
.dm-pt__hole-line { inline-size: 41%; block-size: 1px; background: rgba(var(--v-theme-on-surface), .18); }
.dm-pt__ring-legend { display: flex; gap: 10px; font-size: .6rem; color: rgba(var(--v-theme-on-surface), .55); }

/* 饼图右侧：TOP6 两列三行 */
.dm-pt__top6 { display: grid; grid-template-columns: auto auto; column-gap: 8px; row-gap: 3px; min-inline-size: 0; flex: 0 1 auto; align-content: center; justify-content: center; font-size: .64rem; font-variant-numeric: tabular-nums; }
.dm-pt__top6-item { display: contents; }
.dm-pt__top6-name { display: inline-flex; align-items: center; gap: 4px; min-inline-size: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: rgba(var(--v-theme-on-surface), .8); justify-self: start; text-align: left; }
.dm-pt__top6-name i { inline-size: 5px; block-size: 5px; border-radius: 50%; flex: 0 0 auto; }
.dm-pt__top6-val { white-space: nowrap; display: inline-flex; align-items: baseline; gap: 2px; justify-self: start; text-align: left; }
.dm-pt__top6-val i { font-style: normal; font-size: .52rem; color: rgba(var(--v-theme-on-surface), .5); }
.dm-pt__top6-val b { font-weight: 700; font-size: .64rem; }
.dm-pt__top6-val .g { color: #10b981; }
.dm-pt__top6-val .b { color: #3b82f6; }
.dm-pt__top6-val .sep { color: rgba(var(--v-theme-on-surface), .35); margin: 0 2px; }




/* 折线图 */
.dm-pt__chart { position: relative; display: flex; align-items: stretch; gap: 0; inline-size: 100%; min-inline-size: 0; padding-inline-start: 52px; }
.dm-pt__ylab {
  position: relative; flex: 0 0 auto; inline-size: 18px; block-size: 216px;
  display: block; margin-inline-start: -10px; margin-inline-end: 10px;  /* 数值整体左移 10px（原 -15px 再右移 5px），绘图区位置不变 */
  font-size: .54rem; line-height: 1;
  color: rgba(var(--v-theme-on-surface), .5); font-variant-numeric: tabular-nums;
  padding-block: 0;
}
/* 所有刻度值右对齐；右侧统一给 GB 留白，保证各行数字右边缘齐平 */
.dm-pt__ylab > span {
  position: absolute; inset-inline: 0; text-align: right; white-space: nowrap;
}
/* 纵轴数值严格与对应刻度线垂直居中 */
.dm-pt__ylab span { transform: translateY(-50%); }
.dm-pt__ylab em { font-style: normal; font-size: .5rem; color: rgba(var(--v-theme-on-surface), .4); }
.dm-pt__plot { flex: 1 1 auto; min-inline-size: 0; display: flex; flex-direction: column; }
.dm-pt__canvas { position: relative; inline-size: 100%; }
/* 末端标签：右侧列，45° 引出线连回折线终点 */
.dm-pt__tags {
  position: absolute; inset-block-start: 0; inset-inline-start: 0;
  /* 高度锁在绘图区（216px = canvas 高），横轴 36px 在下方 → 最下方名称不会越过底部横轴 */
  block-size: 216px; inline-size: 52px; inset-inline-end: auto;
  display: flex; flex-direction: column;
  overflow-y: auto; overflow-x: hidden;
  /* 需要能接滚轮/触摸，否则滚不动（原为 none，只给 tag 开了 auto） */
  pointer-events: auto;
  z-index: 1;
  scrollbar-width: none;              /* 隐藏滚动条，保持图形干净 */
  overscroll-behavior: contain;
  /* 底部渐隐：以圆点和文字为中心往下由实转虚，提示"还有更多" */
  -webkit-mask-image: linear-gradient(to bottom, #000 0, #000 calc(100% - 20px), transparent 100%);
  mask-image: linear-gradient(to bottom, #000 0, #000 calc(100% - 20px), transparent 100%);
}
.dm-pt__tags::-webkit-scrollbar { display: none; }
.dm-pt__tag {
  /* 流式排列：一行一个站点，从容器顶部（= 纵轴顶部数值）往下排，超出可上下滚动 */
  position: relative; inset-inline-start: auto; transform: none;
  flex: 0 0 auto;
  display: flex; align-items: center; gap: 4px;
  block-size: 16px; max-inline-size: 100%;
  padding-inline-start: 8px;
  font-size: .5rem; line-height: 1; white-space: nowrap;
  color: rgba(var(--v-theme-on-surface), .7); font-variant-numeric: tabular-nums;
  pointer-events: auto; cursor: pointer; transition: opacity .15s ease, color .15s ease;
}
.dm-pt__tag.is-dim { opacity: .3; }
.dm-pt__tag:hover { color: rgb(var(--v-theme-on-surface)); }
.dm-pt__tag.is-focus { color: rgb(var(--v-theme-primary)); font-weight: 700; }
.dm-pt__tag > i {
  position: absolute; inset-inline-start: 1px; inset-block-start: 50%;
  inline-size: 4px; block-size: 4px; border-radius: 50%;
  transform: translateY(-50%);
}
.dm-pt__svg { display: block; inline-size: 100%; max-inline-size: 100%; block-size: 144px; overflow: visible; }
/* 新增坐标系图表统一高度：原 144 + 1/2 = 216（对应 script 里的 CHART_H）*/
.dm-pt__svg--tall { block-size: 216px; }
/* 该页全部图表：x 轴文字以右上角为圆心逆时针 45° */
/* 横轴刻度：右缘锚在网格线百分比处，以右上角为圆心逆时针 45° */
.dm-pt__xaxis > .dm-pt__xtick {
  position: absolute;
  inset-block-start: 2px;
  white-space: nowrap;
  transform: translateX(-100%) rotate(-45deg);
  transform-origin: top right;
}
.dm-pt__xtick.is-tilt {
  display: inline-block;
  white-space: nowrap;
}
/* 折线图背景网格线（与下方 8 格数据版块区分命名） */
.dm-pt__gridline { stroke: rgba(var(--v-theme-on-surface), .12); stroke-width: 1; vector-effect: non-scaling-stroke; }
.dm-pt__path { fill: none; stroke-width: 1.6; stroke-linejoin: round; stroke-linecap: round; vector-effect: non-scaling-stroke; }
.dm-pt__xaxis {
  position: relative;
  /* 绝对定位：每个刻度右缘精确落在网格线所在百分比，与纵向分割线严格对齐 */
  display: block;
  min-block-size: 36px;
  inline-size: 100%; max-inline-size: 100%; font-size: .58rem; line-height: 1.2;
  color: rgba(var(--v-theme-on-surface), .55); font-variant-numeric: tabular-nums;
}
/* 图表左下角单位说明：右缘与折线图左边缘（绘图区角）对齐 */
.dm-pt__unit {
  /* 右缘与纵轴维度数值右缘对齐（ylab 数值 text-align:right，且右侧留了 10px 间距）*/
  position: absolute; inset-inline-end: calc(100% + 10px); inset-inline-start: auto; inset-block-start: 0;
  margin-inline-end: 0; white-space: nowrap; text-align: end;
  font-size: .5rem; font-weight: 600; color: rgba(var(--v-theme-on-surface), .45); letter-spacing: .01em;
}
.dm-pt__xaxis > span { justify-self: center; white-space: nowrap; }
/* 倾斜后需要额外纵向空间，且从顶部开始而不是垂直居中 */
.dm-pt__xaxis { min-block-size: 30px; align-items: start; }
/* 横轴刻度恒为 7 个、全部显示、等分居中：7/15/30 日视图都是平均分布。
   注意：绝对定位的 .dm-pt__unit 也计入 nth-child 序号，所以这里绝不能再用隔项隐藏，
   否则被隐藏的会是第 1/3/5/7 个刻度，可见刻度变成 2/4/6/7（末尾两个挤在一起）。 */

/* ===== 站点数据卡片：弧角矩形，横向不少于两列 ===== */
.dm-pt__cards {
  display: grid;
  /* 纯 CSS 自适应：容器越宽列数越多，卡片宽度随 1fr 均分（不固定像素、不限 2 列） */
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
  align-content: start;
  justify-content: stretch;
  inline-size: 100%;
}

/* 冻结区：下载/上传 + 搜索栏，粘在滚动容器顶部 */
.dm-pt__headbar {
  position: sticky;
  inset-block-start: 0;
  z-index: 25;
  background: rgb(var(--v-theme-surface));
}
/* 站点搜索栏 */
.dm-pt__search {
  display: flex; align-items: center; gap: 8px;
  padding-block: 6px 4px;
  border-block-end: 1px solid rgba(var(--v-theme-on-surface), .12);
}
.dm-pt__search-input {
  flex: 1 1 auto; min-inline-size: 0;
  font: inherit; font-size: .76rem;
  padding: 5px 10px; border-radius: 999px;
  border: 1px solid rgba(var(--v-theme-on-surface), .22);
  background: rgba(var(--v-theme-on-surface), .04);
  color: inherit;
}
.dm-pt__search-input:focus { outline: none; border-color: rgba(var(--v-theme-primary), .5); }
.dm-pt__search-count { flex: 0 0 auto; font-size: .7rem; opacity: .6; font-variant-numeric: tabular-nums; }
.dm-pt__search-clear {
  flex: 0 0 auto; font: inherit; font-size: .7rem; cursor: pointer;
  padding: 4px 10px; border-radius: 999px; color: inherit;
  border: 1px solid rgba(var(--v-theme-on-surface), .22);
  background: rgba(var(--v-theme-on-surface), .04);
}
.dm-pt__card {
  display: flex; flex-direction: column; gap: 8px;
  padding: 10px 12px;
  border: 1px solid rgba(var(--v-theme-on-surface), .14);
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface), .03);
  min-inline-size: 0;
}
.dm-pt__card-head { display: flex; align-items: center; gap: 6px; font-size: .82rem; line-height: 1.2; min-inline-size: 0; }
.dm-pt__card-head i { inline-size: 9px; block-size: 9px; border-radius: 50%; flex: 0 0 auto; }
.dm-pt__card-head b { font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* 分割线 */
.dm-pt__card-sep { block-size: 1px; background: rgba(var(--v-theme-on-surface), .12); }
/* 传下载 2 列 × 3 行 */
/* 上传 / 下载两列：内容左对齐不拉伸，列间距 40px */
.dm-pt__card-grid {
  display: grid;
  /* 原来是 max-content max-content，内容一长就撑破卡片；改成两列均分 + 可收缩 */
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 10px;
  justify-content: stretch;
  min-inline-size: 0;
}
.dm-pt__card-cell { display: flex; flex-direction: column; gap: 1px; min-inline-size: 0; }
.dm-pt__card-cell > span { font-size: .62rem; color: rgba(var(--v-theme-on-surface), .55); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-inline-size: 100%; }
.dm-pt__card-cell > b { font-size: .74rem; font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-inline-size: 100%; }
/* 标题绿/蓝，数值绿/蓝 */
.dm-pt__card-cell > span.g, .dm-pt__card-cell > b.g { color: #10b981; }
.dm-pt__card-cell > span.b, .dm-pt__card-cell > b.b { color: #3b82f6; }
/* 分享率 / 魔力 / 时魔 / 积分 */
.dm-pt__card-rows { display: flex; flex-direction: column; gap: 3px; font-size: .7rem; color: rgba(var(--v-theme-on-surface), .72); min-inline-size: 0; overflow: hidden; }
.dm-pt__card-rows b { font-weight: 700; font-variant-numeric: tabular-nums; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dm-pt__card-rows b.is-warn { color: #f59e0b; }   /* 分享率 < 1：橙黄 */
.dm-pt__card-rows b.is-good { color: #10b981; }   /* 分享率 > 10：绿 */
.dm-pt__card-rows b.is-plain { color: rgb(var(--v-theme-on-surface)); }  /* 其余：白 */

/* 站点数据明细：固定 3 行高度 + 纵向滚动 */
.dm-pt__table { border-top: 1px solid var(--dm-line); max-inline-size: 100%; overflow: clip; }
/* 11 列表格比卡片宽时，只在表格内部横向滚动，绝不溢出到相邻插件 */
.dm-pt__trow {
  display: grid;
  grid-template-columns: minmax(64px, 1fr) repeat(10, 56px);
  min-inline-size: max-content;
  align-items: center; gap: 3px; padding: 4px 0;
  font-size: .68rem; font-variant-numeric: tabular-nums;
  border-bottom: 1px solid rgba(var(--v-theme-on-surface), .06);
}
.dm-pt__trow > span { text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dm-pt__trow > span:first-child { text-align: left; }
.dm-pt__trow--head {
  position: sticky; inset-block-start: 0; z-index: 3;
  font-size: .64rem; font-weight: 600; color: rgba(var(--v-theme-on-surface), .72);
  border-bottom: 1px solid var(--dm-line);
  /* 毛玻璃表头：上滑时下方明细不再透出糊成一片 */
  background: rgba(var(--v-theme-surface), .88);
  -webkit-backdrop-filter: blur(10px) saturate(1.5);
  backdrop-filter: blur(10px) saturate(1.5);
  box-shadow: 0 8px 12px -10px rgba(0, 0, 0, .55);
}
.dm-pt__site { display: inline-flex; align-items: center; gap: 4px; min-inline-size: 0; }
/* 明细表里的站点名：固定 4 字位、左对齐，超过 4 字时第 4 字渐隐（同折线图标签规则） */
.dm-pt__lbl--site { inline-size: auto; min-inline-size: 4em; text-align: left; }
.dm-pt__tbody {
  max-inline-size: 100%;
  block-size: calc((0.68rem * 1.2 + 8px) * 5 + 22px + 2px);
  overflow: auto; overscroll-behavior: contain; padding-right: 4px;
  scrollbar-width: thin; scrollbar-color: rgba(var(--v-theme-on-surface), .3) transparent;
}
.dm-pt__tbody::-webkit-scrollbar { width: 8px; }
.dm-pt__tbody::-webkit-scrollbar-track { background: transparent; }
.dm-pt__tbody::-webkit-scrollbar-thumb { background: rgba(var(--v-theme-on-surface), .26); border-radius: 8px; border: 2px solid transparent; background-clip: content-box; }
.dm-pt__trow .g { color: #10b981; }
.dm-pt__trow .b { color: #3b82f6; }
.dm-pt__top6 > .dm-pt__empty { grid-column: 1 / -1; }
.dm-pt__empty { margin-top: 8px; font-size: .72rem; color: rgba(var(--v-theme-on-surface), .55); }

/* 窄屏：图表上下堆叠，明细列收窄 */
@container (width < 420px) {
  .dm-pt__pair { grid-template-columns: minmax(0, 1fr); }
  .dm-pt__cell-label { font-size: .62rem; }
  .dm-pt__cell-value { font-size: .82rem; }
  .dm-pt__trow { grid-template-columns: minmax(56px, 1fr) repeat(10, 46px); font-size: .62rem; }
  .dm-pt__tbody { block-size: calc((0.62rem * 1.2 + 8px) * 5 + 22px + 2px); }
}
/* 更窄才把圆环与站点数据改为上下排 */
@container (width < 340px) {
  .dm-pt__pies { flex-direction: column; gap: 10px; }
  .dm-pt__donut { inline-size: 120px; block-size: 120px; }
  .dm-pt__top6 { margin-top: 2px; }
  .dm-pt__ylab { inline-size: 26px; }
  .dm-pt__chart { padding-inline-start: 48px; }
  .dm-pt__tags { inline-size: 48px; }
  .dm-pt__ylab { inline-size: 16px; margin-inline-start: -7px; margin-inline-end: 7px; }
  .dm-pt__xaxis { font-size: .52rem; }
}

/* ===== 板块 tab（整页模式）===== */
.dm-tabs { display: flex; justify-content: center; align-items: center; gap: 4px; margin: 2px 0 8px; flex: 0 0 auto; flex-wrap: nowrap; max-width: 100%; overflow: hidden; }
.dm-tabs::-webkit-scrollbar { display: none; }
.dm-tab {
  flex: 1 1 0; min-width: 0; max-width: 116px; height: 24px; padding: 0 6px;
  font: inherit; font-size: 12px; line-height: 1; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis;
  border-radius: 7px; border: 1px solid rgba(148, 163, 184, .35);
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

/* ===== 单图占满整行 ===== */
.dm-pt__pair--single { grid-template-columns: 1fr; }

/* ===== 做种分布柱状图 ===== */
.dm-seed {
  display: flex; align-items: flex-end; justify-content: space-between;
  gap: 6px; height: 132px; padding: 6px 2px 0;
}
.dm-seed__col { flex: 1; display: flex; flex-direction: column; align-items: center; min-width: 0; }
.dm-seed__stack {
  position: relative; width: 100%; height: 100%;
  display: flex; flex-direction: column; justify-content: flex-end; align-items: center;
}
.dm-seed__val { font-size: 10px; opacity: .75; margin-bottom: 2px; }
.dm-seed__bar {
  width: 70%; max-width: 34px; border-radius: 4px 4px 2px 2px;
  background: linear-gradient(180deg, #60a5fa, #3b82f6);
  transition: height .3s ease;
}
.dm-seed__lab { margin-top: 5px; font-size: 10px; opacity: .8; white-space: nowrap; }
.dm-seed__size { font-size: 9px; opacity: .5; white-space: nowrap; }

/* ===== 图例 ===== */
.dm-pt__legend { display: inline-flex; align-items: center; gap: 4px; margin-left: 10px; font-size: 10px; opacity: .7; }
.dm-pt__legend i { width: 8px; height: 3px; border-radius: 2px; display: inline-block; margin-left: 6px; }
/* ---------- 数据统计板块 ---------- */
.dm-stats { display: flex; flex-direction: column; gap: 10px; margin-top: 6px; min-width: 0; flex: 0 0 auto; }
.dm-stats__cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); grid-template-rows: repeat(2, auto); gap: 8px; }
.dm-stats__card {
  display: flex; flex-direction: column; align-items: center; justify-content: flex-start;
  gap: 0; min-inline-size: 0; text-align: center;
  /* 8 个方框高度宽度统一 */
  min-block-size: 66px; block-size: 100%;
  border: 1px solid var(--dm-line); border-radius: 10px; padding: 7px 8px;
  background: rgb(var(--v-theme-surface));
}
.dm-stats__label { flex: 0 0 auto; font-size: .7rem; color: rgb(var(--v-theme-on-surface), .6); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-inline-size: 100%; }
/* 数值 + 单位：占满标题之外的剩余空间，无单位时数值垂直居中 */
.dm-stats__valwrap { flex: 1 1 auto; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 1px; min-block-size: 0; }
.dm-stats__value { font-size: .86rem; font-weight: 750; line-height: 1.2; overflow-wrap: anywhere; }
.dm-stats__unit { font-size: .64rem; line-height: 1.1; color: rgb(var(--v-theme-on-surface), .55); }
/* 上传蓝 / 下载绿 */
.dm-stats__value.is-up { color: #3b82f6; }
.dm-stats__value.is-down { color: #10b981; }

/* 日期条：横向滚动，左侧恒为最新 */
.dm-stats__dates {
  display: flex; gap: 6px; overflow-x: auto; overflow-y: hidden;
  padding-block-end: 4px; scrollbar-width: thin;
}
.dm-stats__dates::-webkit-scrollbar { block-size: 5px; }
.dm-stats__dates::-webkit-scrollbar-thumb { background: rgba(148, 163, 184, .4); border-radius: 3px; }
.dm-stats__date {
  flex: 0 0 auto; white-space: nowrap; cursor: pointer; font: inherit;
  font-size: .72rem; padding: 4px 9px; border-radius: 7px;
  border: 1px solid rgba(148, 163, 184, .35); background: transparent;
  color: inherit; opacity: .72; transition: all .16s;
}
.dm-stats__date:hover { opacity: 1; border-color: rgb(var(--v-theme-primary)); }
.dm-stats__date.on {
  opacity: 1; border-color: rgb(var(--v-theme-primary));
  background: rgba(var(--v-theme-primary), .12); color: rgb(var(--v-theme-primary)); font-weight: 650;
}

/* 站点下拉 + 日周月 */
/* 站点下拉 + 日/周/月 排成一行（不换行） */
.dm-stats__controls { display: flex; align-items: center; gap: 8px; flex-wrap: nowrap; min-inline-size: 0; }
.dm-stats__site-sel {
  flex: 1 1 auto; min-inline-size: 0; max-inline-size: 170px;
  /* 高度与右侧「日/周/月」按钮组（.74rem + 4px padding ≈ 24px）严格对齐 */
  --v-input-control-height: 24px;
  --v-field-input-min-height: 24px;
}
.dm-stats__site-sel :deep(.v-field) { border-radius: 8px; }
.dm-stats__site-sel :deep(.v-field__input) { min-block-size: 24px; padding-block: 0; font-size: .74rem; }
.dm-stats__site-sel :deep(.v-field__append-inner) { padding-block: 0; }
.dm-stats__site-sel :deep(.v-select__selection) { font-size: .74rem; }
.dm-stats__site-sel :deep(.v-field) { font-size: .78rem; }
.dm-stats__gran { flex: 0 0 auto; display: inline-flex; gap: 0; border: 1px solid rgba(148, 163, 184, .35); border-radius: 8px; overflow: hidden; }
.dm-stats__gran-btn {
  font: inherit; font-size: .74rem; padding: 4px 14px; cursor: pointer;
  background: transparent; color: inherit; opacity: .72; border: 0; transition: all .16s;
}
.dm-stats__gran-btn + .dm-stats__gran-btn { border-inline-start: 1px solid rgba(148, 163, 184, .35); }
.dm-stats__gran-btn:hover { opacity: 1; }
.dm-stats__gran-btn.on { opacity: 1; background: rgba(var(--v-theme-primary), .14); color: rgb(var(--v-theme-primary)); font-weight: 650; }

.dm-stats__block {
  border: 1px solid var(--dm-line); border-radius: 10px; padding: 8px 10px;
  background: rgb(var(--v-theme-surface)); min-width: 0;
}
.dm-stats__fb { margin-inline-start: 4px; font-style: normal; font-size: .62rem; color: rgb(var(--v-theme-on-surface), .45); }
.dm-stats__blockhead { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-block-end: 6px; font-size: .8rem; }
.dm-stats__blockhead span { font-size: .68rem; color: rgb(var(--v-theme-on-surface), .55); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* 折线图 */
/* 图表：照「流量分布」折线图版式 —— 左侧刻度列 + 横纵网格 + 画布 + 底部刻度 */
.dm-stats__chart-wrap { display: flex; gap: 6px; block-size: 252px; min-inline-size: 0; }   /* 原 168px，按需求 +50% */
.dm-stats__ylab { flex: 0 0 auto; inline-size: 40px; position: relative; font-size: .6rem; color: rgb(var(--v-theme-on-surface), .5); font-variant-numeric: tabular-nums; }
.dm-stats__ylab > span {
  /* 刻度数值绝对定位到对应高度；右对齐，和下方 GB/xx 单位同一条右基线 */
  position: absolute; inset-inline-end: 4px; transform: translateY(-50%);
  white-space: nowrap; line-height: 1;
}
.dm-stats__ylab > span { position: absolute; inset-inline-end: 0; transform: translateY(-50%); white-space: nowrap; }
.dm-stats__plot { flex: 1 1 auto; min-inline-size: 0; display: flex; flex-direction: column; }
.dm-stats__canvas { flex: 1 1 auto; min-block-size: 0; }
.dm-stats__svg { display: block; inline-size: 100%; block-size: 100%; }
.dm-stats__grid { stroke: rgba(var(--v-theme-on-surface), .1); stroke-width: 1; vector-effect: non-scaling-stroke; }
.dm-stats__line { fill: none; stroke-width: 2.2; vector-effect: non-scaling-stroke; stroke-linejoin: round; stroke-linecap: round; }
.dm-stats__line.up { stroke: #3b82f6; }
.dm-stats__line.down { stroke: #10b981; }   /* 实线，与周期明细「↓」同色 */
.dm-stats__xaxis { position: relative; flex: 0 0 auto; block-size: 26px; font-size: .6rem; color: rgb(var(--v-theme-on-surface), .5); font-variant-numeric: tabular-nums; }
.dm-stats__xaxis > span { position: absolute; top: 0; transform: translateX(-50%); white-space: nowrap; }
.dm-stats__xaxis > span.dm-stats__xunit {
  /* 单位文字右对齐纵轴刻度数值：移出绘图区，右边缘贴住 plot 左沿 */
  inset-inline-start: auto; inset-inline-end: calc(100% + 4px); transform: none;
  color: rgb(var(--v-theme-on-surface), .38); font-size: .58rem;
}
.dm-stats__xaxis span {
  position: absolute; font-size: .6rem; white-space: nowrap;
  color: rgb(var(--v-theme-on-surface), .5);
  /* 以文字右上角为圆心逆时针 45°：translateX(-100%) 先把右边缘对到刻度线，
     再绕 transform-origin(100% 0) 即右上角旋转，文字向左下斜排 */
  transform-origin: 100% 0;
  transform: translateX(-100%) rotate(-45deg);
}
.dm-stats__legend { display: flex; gap: 12px; justify-content: flex-end; align-items: center; margin-block-start: 4px; font-size: .68rem; color: rgb(var(--v-theme-on-surface), .55); }
.dm-stats__legend i { display: inline-block; inline-size: 9px; block-size: 9px; border-radius: 2px; margin-inline-end: 3px; }
.dm-stats__legend i.dash { background: none !important; border-top: 2px solid #10b981; block-size: 0; border-radius: 0; }
.dm-stats__legend i.up { background: #16a34a; }
.dm-stats__legend i.down { background: #dc2626; }

/* 周期明细表：7 列 */
/* 周期明细：数值一律完整显示，超出时整表左右滑动 */
.dm-stats__table { display: flex; flex-direction: column; font-size: .76rem; overflow-x: auto; overflow-y: hidden; }
.dm-stats__tr {
  display: grid;
  grid-template-columns: 88px 92px 112px 62px 70px 62px 92px;
  gap: 8px; padding: 5px 4px; align-items: center;
  min-inline-size: 630px;                 /* 不足则横向滚动，不压缩不省略 */
  border-block-end: 1px solid var(--dm-line);
}
.dm-stats__tr--head { font-size: .68rem; font-weight: 600; color: rgb(var(--v-theme-on-surface), .55); }
.dm-stats__tr:last-child { border-block-end: 0; }
.dm-stats__tr > span { overflow: visible; text-overflow: clip; white-space: nowrap; }
.dm-stats__tr em { font-style: normal; font-size: .72rem; }
.dm-stats__tr .is-up { color: #16a34a; }
.dm-stats__tr .is-down { color: #dc2626; }
/* 站点名跳转链接：MP 紫 + 外链小图标 */
.dm-jump {
  display: inline-flex; align-items: center; gap: 3px; max-inline-size: 100%;
  /* 文字沿用原色（站点数据用 dlColor 站点色、明细用默认色），紫色只给图标 */
  color: inherit; text-decoration: none;
}
.dm-jump:hover { text-decoration: underline; }
.dm-jump > b { font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dm-jump__icon {
  inline-size: 10px; block-size: 10px; flex: 0 0 auto; opacity: .9;
  /* 跳转图标固定用 MP 紫，不跟随文字颜色 */
  color: rgb(var(--v-theme-primary));
}
.dm-stats__site { display: inline-flex; align-items: center; gap: 4px; min-inline-size: 0; font-weight: 600; overflow: hidden; max-inline-size: 88px; }
.dm-stats__dot { flex: 0 0 auto; inline-size: 6px; block-size: 6px; border-radius: 50%; }
.dm-stats__site > a, .dm-stats__site > .dm-stats__name { min-inline-size: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dm-stats__site .dm-jump { white-space: nowrap; overflow: hidden; }
.dm-stats__empty { padding: 12px 4px; text-align: center; font-size: .74rem; color: rgb(var(--v-theme-on-surface), .5); }
.dm-stats__empty--chart {
  /* 图表空态与 .dm-stats__chart-wrap 等高：刷新瞬间无数据时页面不塌陷、不跳动 */
  display: flex; align-items: center; justify-content: center;
  min-block-size: 252px; padding-block: 0;
}

</style>
