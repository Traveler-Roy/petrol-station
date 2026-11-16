import { uiActionMixin } from "./ui-actions.js";

import { todayState } from "./today-state.js";
import { ToastRegion } from "./notifications.js";
// 全局导航外壳：顶部栏 + 侧边导航抽屉由本模块持久挂载并响应式渲染。
// app.js 不再直接改写这里的 DOM，而是通过 PetrolGlobalNavigation.setState()
// 更新状态、通过 onNavigate/onBusinessDayChange/onStationChange 注册业务回调。
// 外壳由 Vue 统一管理；缺失运行时属于启动错误，不提供第二套原生导航。
import { reactive, onMounted, onBeforeUnmount, ref, watch, nextTick } from "vue";

const DEFAULT_STATION_NAME = "盈曦建北加油站";

export const state = reactive({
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
  appVersion: "",
  buildId: "",
  versionLoaded: false,
  switchStatusType: "",
  switchStatusText: "",
});

const handlers = {
  navigate: null, // (view) => void，视图切换（抽屉关闭由外壳处理）
  businessDayChange: null, // (businessDate) => void
  stationChange: null, // (stationName) => void
};

const ASSETS = "/assets/home/";
const NAV_LINKS = [
  { view: "today", label: "工作台", image: "01-workbench.png" },
  { view: "forms", label: "表单整理", image: "02-forms.png" },
  { view: "report-preview", label: "报表预览", image: "03-reports.png" },
  { view: "analytics", label: "经营数据看板", image: "04-dashboard.png" },
  { view: "customer-analysis", label: "客户运营", image: "05-customers.png" },
  { view: "history", label: "历史业务日", image: "06-history.png", secondary: true },
  { view: "settings", label: "系统设置", image: "07-settings.png" },
];
function activeSection() { return state.activeView === "today" && todayState.shiftDetailOpen ? "forms" : state.activeView; }

export const GlobalDrawer = {
  setup() {
    watch(() => state.drawerOpen, async open => {
      await nextTick();
      const drawer = document.getElementById('global-nav-drawer');
      if (open) drawer?.querySelector('.nav-link.active, .nav-link')?.focus();
      else if (drawer?.contains(document.activeElement)) document.getElementById('global-nav-toggle')?.focus();
    });
  },
  data: () => ({ nav: state, links: NAV_LINKS, assets: ASSETS, tip: null }),
  computed: { activeSection },
  methods: {
    go(view) {
      this.tip = null;
      if (typeof handlers.navigate === "function") return handlers.navigate(view);
    },
    showTip(event, label) { this.tip = { label, top: event.currentTarget.getBoundingClientRect().top }; },
    close() { setDrawerOpen(false); },
  },
  template: `
    <div class="logo-block">
      <button class="rail-brand" type="button" aria-label="加油站表单整理系统 · 工作台" title="加油站表单整理系统" @click="go('today')"><img :src="assets + 'app-icon.png'" alt="" /></button>
      <div class="brand-title">加油站表单<br>整理系统</div>
      <button id="global-nav-close" class="nav-drawer-close" type="button" aria-label="关闭导航" @click="close">关闭</button>
    </div>
    <nav class="side-nav" aria-label="功能导航">
      <button v-for="link in links" :key="link.view" type="button" :class="['nav-link', { active: activeSection === link.view, 'nav-link-secondary': link.secondary }]" :data-target-view="link.view" :aria-label="link.label" :aria-current="activeSection === link.view ? 'page' : null" @click="go(link.view)" @mouseenter="showTip($event, link.label)" @mouseleave="tip = null" @focus="showTip($event, link.label)" @blur="tip = null">
        <img class="rail-icon" :src="assets + link.image" alt="" />
        <span class="nav-label"><strong>{{ link.label }}</strong><small v-if="link.view === 'today'" id="today-nav-status">{{ nav.todayStatus }}</small></span>
      </button>
    </nav>
    <div class="sidebar-utilities">
      <button type="button" :class="{ active: nav.activeView === 'help' }" data-target-view="help" aria-label="帮助与使用说明" title="帮助与使用说明" @click="go('help')">帮助</button>
    </div>
    <div class="station-card" tabindex="0" aria-label="当前站点与版本">
      <span class="station-indicator" aria-hidden="true"></span>
      <div class="station-card-detail"><strong id="station-card-name">{{ nav.stationName }}</strong><span id="app-version" :title="nav.buildId">{{ nav.appVersion ? 'v' + nav.appVersion : nav.versionLoaded ? '未提供版本号' : '读取中…' }}</span><span>本地部署</span></div>
    </div>
    <span v-if="tip" class="rail-tooltip" :style="{ top: tip.top + 'px' }" aria-hidden="true">{{ tip.label }}</span>
  `,
};

export const TopBar = {
  mixins: [uiActionMixin],
  components: { ToastRegion },
  setup() {
    const root = ref(null);
    let cleanup;
    onMounted(() => { cleanup = trackTopbarHeight(root.value.parentElement); });
    onBeforeUnmount(() => cleanup?.());
    return { root };
  },
  data: () => ({ nav: state }),
  computed: { pageTitle() { return NAV_LINKS.find(link => link.view === activeSection())?.label || "帮助与使用说明"; } },
  methods: {
    openDrawer() { setDrawerOpen(true); },
    onBusinessDayChange(event) {
      const requested = event.target.value;
      // A native select changes before the asynchronous draft guard runs.
      // Keep it on the committed context; Vue updates it after a successful switch.
      event.target.value = state.activeBusinessDate;
      if (typeof handlers.businessDayChange === "function") return handlers.businessDayChange(requested);
    },
    onStationChange(event) {
      const requested = event.target.value;
      event.target.value = state.activeStation;
      if (typeof handlers.stationChange === "function") return handlers.stationChange(requested);
    },
  },
  template: `
    <span ref="root" hidden></span><ToastRegion />
    <button id="global-nav-toggle" class="menu-btn" type="button" aria-label="打开导航" aria-controls="global-nav-drawer" :aria-expanded="nav.drawerOpen" @click="openDrawer">导航</button>
    <strong id="topbar-page-title">{{ pageTitle }}</strong>
    <label class="top-day-switcher">业务日
      <select id="business-day-select" :value="nav.activeBusinessDate" @change="onBusinessDayChange">
        <option v-if="!nav.businessDays.length" value="">暂无历史</option>
        <option v-for="day in nav.businessDays" :key="day" :value="day">{{ day }}</option>
      </select>
    </label>
    <button id="top-new-business-day" class="secondary-button top-new-business-day" type="button" @click="runAction($event)" :disabled="actionBusy('top-new-business-day')">导入新业务日</button>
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
    <span class="local-status" :class="{ disconnected: nav.healthText.includes('未连接') }" :title="nav.healthText"><span aria-hidden="true"></span><span id="health-text">{{ nav.healthText }}</span></span>
  `,
};

function setDrawerOpen(open) { state.drawerOpen = Boolean(open); }
let topbarResizeObserver = null;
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
  return () => { topbarResizeObserver?.disconnect(); window.removeEventListener("resize", update); };
}

export const PetrolGlobalNavigation = {
  get mounted() { return true; },
  state,
  getState() { return { ...state }; },
  setState(patch) {
    Object.assign(state, patch || {});
  },
  openNav() { this.setState({ drawerOpen: true }); },
  closeNav() { this.setState({ drawerOpen: false }); },
  isNavOpen() { return Boolean(state.drawerOpen); },
  onNavigate(handler) { handlers.navigate = handler; },
  onBusinessDayChange(handler) { handlers.businessDayChange = handler; },
  onStationChange(handler) { handlers.stationChange = handler; },

};
