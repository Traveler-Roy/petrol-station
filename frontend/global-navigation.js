// 全局导航外壳：顶部栏 + 侧边导航抽屉由本模块持久挂载并响应式渲染。
// app.js 不再直接改写这里的 DOM，而是通过 window.PetrolGlobalNavigation.setState()
// 更新状态、通过 onNavigate/onBusinessDayChange/onStationChange 注册业务回调。
// Vue 不可用时 mountShell() 返回 false，app.js 走 index.html 原生回退标记与自有事件绑定。
const { createApp } = window.PetrolVue || {};
const reactive = (window.PetrolVue && window.PetrolVue.reactive) || ((value) => value);

const DEFAULT_STATION_NAME = "盈曦建北加油站";

const state = reactive({
  drawerOpen: false,
  activeView: "today",
  stationName: DEFAULT_STATION_NAME,
  stations: null, // null=加载中；[]=未配置站点
  activeStation: "",
  stationSwitcherDisabled: false,
  businessDays: [],
  activeBusinessDate: "",
  todayStatus: "等待数据",
  healthText: "本地数据 · 正常",
  switchStatusType: "",
  switchStatusText: "",
});

const handlers = {
  navigate: null, // (view) => void，视图切换（抽屉关闭由外壳处理）
  businessDayChange: null, // (businessDate) => void
  stationChange: null, // (stationName) => void
};

const NAV_LINKS = [
  { view: "today", label: "今日工作", icon: "clipboard", status: true },
  { view: "report-preview", label: "报表预览", glyph: "▦", hint: "补录与出报" },
  { view: "analytics", label: "经营数据看板", icon: "chart" },
  { view: "customer-analysis", label: "客户运营", icon: "person" },
  { view: "history", label: "历史业务日", icon: "calendar", hint: "修订与追溯", secondary: true },
];

const GlobalDrawer = {
  data: () => ({ nav: state, links: NAV_LINKS }),
  methods: {
    go(view) {
      if (typeof handlers.navigate === "function") handlers.navigate(view);
    },
    close() { setDrawerOpen(false); },
  },
  template: `
    <div class="logo-block">
      <div class="fuel-logo" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 21V4a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v17M4 21h12M8 7h4m4-1 3 3v8a2 2 0 0 0 4 0v-5l-3-3" /></svg></div>
      <div class="brand-title">加油站表单智能整理系统</div>
      <button id="global-nav-close" class="nav-drawer-close" type="button" aria-label="关闭导航" @click="close">×</button>
    </div>
    <nav class="side-nav">
      <button v-for="link in links" :key="link.view" type="button" :class="['nav-link', { active: nav.activeView === link.view, 'nav-link-secondary': link.secondary }]" :data-target-view="link.view" @click="go(link.view)">
        <span v-if="link.icon" class="nav-icon" :data-icon="link.icon" aria-hidden="true"></span>
        <span v-else class="nav-icon" aria-hidden="true">{{ link.glyph }}</span>
        <span><strong>{{ link.label }}</strong><small v-if="link.status" id="today-nav-status">{{ nav.todayStatus }}</small><small v-else-if="link.hint">{{ link.hint }}</small></span>
      </button>
    </nav>
    <div class="sidebar-utilities">
      <button type="button" :class="{ active: nav.activeView === 'settings' }" data-target-view="settings" @click="go('settings')">系统设置</button>
      <button type="button" :class="{ active: nav.activeView === 'help' }" data-target-view="help" @click="go('help')">帮助与使用说明</button>
    </div>
    <div class="station-card"><div class="station-mark">站</div><strong id="station-card-name">{{ nav.stationName }}</strong><span>版本：V3.0.0</span><span>本地部署</span></div>
  `,
};

const TopBar = {
  data: () => ({ nav: state }),
  methods: {
    openDrawer() { setDrawerOpen(true); },
    onBusinessDayChange(event) {
      if (typeof handlers.businessDayChange === "function") handlers.businessDayChange(event.target.value);
    },
    onStationChange(event) {
      if (typeof handlers.stationChange === "function") handlers.stationChange(event.target.value);
    },
  },
  template: `
    <button id="global-nav-toggle" class="menu-btn" type="button" aria-label="打开导航" @click="openDrawer">☰</button>
    <strong id="topbar-station-name">{{ nav.stationName }}</strong>
    <label class="top-day-switcher">业务日
      <select id="business-day-select" :value="nav.activeBusinessDate" @change="onBusinessDayChange">
        <option v-if="!nav.businessDays.length" value="">暂无历史</option>
        <option v-for="day in nav.businessDays" :key="day" :value="day">{{ day }}</option>
      </select>
    </label>
    <button id="top-new-business-day" class="secondary-button top-new-business-day" type="button">导入新业务日</button>
    <label class="top-day-switcher top-station-switcher">站点
      <select id="station-select" :value="nav.activeStation" :disabled="nav.stationSwitcherDisabled" @change="onStationChange">
        <option v-if="nav.stations === null" value="">加载中…</option>
        <option v-else-if="!nav.stations.length" value="">未配置站点</option>
        <template v-else>
          <option v-for="name in nav.stations" :key="name" :value="name">{{ name }}</option>
        </template>
      </select>
    </label>
    <span id="station-switch-status" class="top-station-status" :class="nav.switchStatusType" role="status" aria-live="polite">{{ nav.switchStatusText }}</span>
    <span class="local-status"><span aria-hidden="true"></span><span id="health-text">{{ nav.healthText }}</span></span>
  `,
};

let drawerApp = null;
let topbarApp = null;
let shellMounted = false;
let topbarResizeObserver = null;

function mount(target, component) {
  if (!target || !createApp) return null;
  target.textContent = "";
  return createApp(component).mount(target);
}

function syncChrome() {
  const drawer = document.getElementById("global-nav-drawer");
  const backdrop = document.getElementById("global-nav-backdrop");
  if (drawer) drawer.hidden = !state.drawerOpen;
  if (backdrop) backdrop.hidden = !state.drawerOpen;
}

function setDrawerOpen(open) {
  state.drawerOpen = Boolean(open);
  syncChrome();
}

function trackTopbarHeight(topbar) {
  const update = () => {
    const height = Math.ceil(topbar.getBoundingClientRect().height);
    document.documentElement.style.setProperty("--global-topbar-height", `${height || 68}px`);
  };
  update();
  topbarResizeObserver?.disconnect();
  if (typeof ResizeObserver === "function") {
    topbarResizeObserver = new ResizeObserver(update);
    topbarResizeObserver.observe(topbar);
  } else {
    window.addEventListener("resize", update);
  }
}

function mountShell() {
  if (shellMounted) return true;
  if (!createApp) return false;
  const drawer = document.getElementById("global-nav-drawer");
  const topbar = document.querySelector(".topbar");
  if (!drawer || !topbar) return false;
  drawerApp = mount(drawer, GlobalDrawer);
  topbarApp = mount(topbar, TopBar);
  shellMounted = Boolean(drawerApp && topbarApp);
  if (shellMounted) {
    syncChrome();
    trackTopbarHeight(topbar);
    const backdrop = document.getElementById("global-nav-backdrop");
    if (backdrop) backdrop.addEventListener("click", () => setDrawerOpen(false));
  }
  return shellMounted;
}

window.PetrolGlobalNavigation = {
  get mounted() { return shellMounted; },
  state,
  getState() { return { ...state }; },
  setState(patch) {
    Object.assign(state, patch || {});
    syncChrome();
  },
  openNav() { this.setState({ drawerOpen: true }); },
  closeNav() { this.setState({ drawerOpen: false }); },
  isNavOpen() { return Boolean(state.drawerOpen); },
  onNavigate(handler) { handlers.navigate = handler; },
  onBusinessDayChange(handler) { handlers.businessDayChange = handler; },
  onStationChange(handler) { handlers.stationChange = handler; },
  mount: mountShell,
};

mountShell();
