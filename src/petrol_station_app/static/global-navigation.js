var PetrolGlobalNavigationBundle = (() => {
  var __defProp = Object.defineProperty;
  var __getOwnPropSymbols = Object.getOwnPropertySymbols;
  var __hasOwnProp = Object.prototype.hasOwnProperty;
  var __propIsEnum = Object.prototype.propertyIsEnumerable;
  var __defNormalProp = (obj, key, value) => key in obj ? __defProp(obj, key, { enumerable: true, configurable: true, writable: true, value }) : obj[key] = value;
  var __spreadValues = (a, b) => {
    for (var prop in b || (b = {}))
      if (__hasOwnProp.call(b, prop))
        __defNormalProp(a, prop, b[prop]);
    if (__getOwnPropSymbols)
      for (var prop of __getOwnPropSymbols(b)) {
        if (__propIsEnum.call(b, prop))
          __defNormalProp(a, prop, b[prop]);
      }
    return a;
  };

  // frontend/global-navigation.js
  var { createApp } = window.PetrolVue || {};
  var reactive = window.PetrolVue && window.PetrolVue.reactive || ((value) => value);
  var DEFAULT_STATION_NAME = "\u76C8\u66E6\u5EFA\u5317\u52A0\u6CB9\u7AD9";
  var state = reactive({
    drawerOpen: false,
    activeView: "today",
    stationName: DEFAULT_STATION_NAME,
    stations: null,
    // null=加载中；[]=未配置站点
    activeStation: "",
    stationSwitcherDisabled: false,
    businessDays: [],
    activeBusinessDate: "",
    todayStatus: "\u7B49\u5F85\u6570\u636E",
    healthText: "\u672C\u5730\u6570\u636E \xB7 \u6B63\u5E38",
    switchStatusType: "",
    switchStatusText: ""
  });
  var handlers = {
    navigate: null,
    // (view) => void，视图切换（抽屉关闭由外壳处理）
    businessDayChange: null,
    // (businessDate) => void
    stationChange: null
    // (stationName) => void
  };
  var NAV_LINKS = [
    { view: "today", label: "\u4ECA\u65E5\u5DE5\u4F5C", icon: "clipboard", status: true },
    { view: "report-preview", label: "\u62A5\u8868\u9884\u89C8", glyph: "\u25A6", hint: "\u8865\u5F55\u4E0E\u51FA\u62A5" },
    { view: "analytics", label: "\u7ECF\u8425\u6570\u636E\u770B\u677F", icon: "chart" },
    { view: "customer-analysis", label: "\u5BA2\u6237\u8FD0\u8425", icon: "person" },
    { view: "history", label: "\u5386\u53F2\u4E1A\u52A1\u65E5", icon: "calendar", hint: "\u4FEE\u8BA2\u4E0E\u8FFD\u6EAF", secondary: true }
  ];
  var GlobalDrawer = {
    data: () => ({ nav: state, links: NAV_LINKS }),
    methods: {
      go(view) {
        if (typeof handlers.navigate === "function") handlers.navigate(view);
      },
      close() {
        setDrawerOpen(false);
      }
    },
    template: `
    <div class="logo-block">
      <div class="fuel-logo" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 21V4a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v17M4 21h12M8 7h4m4-1 3 3v8a2 2 0 0 0 4 0v-5l-3-3" /></svg></div>
      <div class="brand-title">\u52A0\u6CB9\u7AD9\u8868\u5355\u667A\u80FD\u6574\u7406\u7CFB\u7EDF</div>
      <button id="global-nav-close" class="nav-drawer-close" type="button" aria-label="\u5173\u95ED\u5BFC\u822A" @click="close">\xD7</button>
    </div>
    <nav class="side-nav">
      <button v-for="link in links" :key="link.view" type="button" :class="['nav-link', { active: nav.activeView === link.view, 'nav-link-secondary': link.secondary }]" :data-target-view="link.view" @click="go(link.view)">
        <span v-if="link.icon" class="nav-icon" :data-icon="link.icon" aria-hidden="true"></span>
        <span v-else class="nav-icon" aria-hidden="true">{{ link.glyph }}</span>
        <span><strong>{{ link.label }}</strong><small v-if="link.status" id="today-nav-status">{{ nav.todayStatus }}</small><small v-else-if="link.hint">{{ link.hint }}</small></span>
      </button>
    </nav>
    <div class="sidebar-utilities">
      <button type="button" :class="{ active: nav.activeView === 'settings' }" data-target-view="settings" @click="go('settings')">\u7CFB\u7EDF\u8BBE\u7F6E</button>
      <button type="button" :class="{ active: nav.activeView === 'help' }" data-target-view="help" @click="go('help')">\u5E2E\u52A9\u4E0E\u4F7F\u7528\u8BF4\u660E</button>
    </div>
    <div class="station-card"><div class="station-mark">\u7AD9</div><strong id="station-card-name">{{ nav.stationName }}</strong><span>\u7248\u672C\uFF1AV3.0.0</span><span>\u672C\u5730\u90E8\u7F72</span></div>
  `
  };
  var TopBar = {
    data: () => ({ nav: state }),
    methods: {
      openDrawer() {
        setDrawerOpen(true);
      },
      onBusinessDayChange(event) {
        if (typeof handlers.businessDayChange === "function") handlers.businessDayChange(event.target.value);
      },
      onStationChange(event) {
        if (typeof handlers.stationChange === "function") handlers.stationChange(event.target.value);
      }
    },
    template: `
    <button id="global-nav-toggle" class="menu-btn" type="button" aria-label="\u6253\u5F00\u5BFC\u822A" @click="openDrawer">\u2630</button>
    <strong id="topbar-station-name">{{ nav.stationName }}</strong>
    <label class="top-day-switcher">\u4E1A\u52A1\u65E5
      <select id="business-day-select" :value="nav.activeBusinessDate" @change="onBusinessDayChange">
        <option v-if="!nav.businessDays.length" value="">\u6682\u65E0\u5386\u53F2</option>
        <option v-for="day in nav.businessDays" :key="day" :value="day">{{ day }}</option>
      </select>
    </label>
    <button id="top-new-business-day" class="secondary-button top-new-business-day" type="button">\u5BFC\u5165\u65B0\u4E1A\u52A1\u65E5</button>
    <label class="top-day-switcher top-station-switcher">\u7AD9\u70B9
      <select id="station-select" :value="nav.activeStation" :disabled="nav.stationSwitcherDisabled" @change="onStationChange">
        <option v-if="nav.stations === null" value="">\u52A0\u8F7D\u4E2D\u2026</option>
        <option v-else-if="!nav.stations.length" value="">\u672A\u914D\u7F6E\u7AD9\u70B9</option>
        <template v-else>
          <option v-for="name in nav.stations" :key="name" :value="name">{{ name }}</option>
        </template>
      </select>
    </label>
    <span id="station-switch-status" class="top-station-status" :class="nav.switchStatusType" role="status" aria-live="polite">{{ nav.switchStatusText }}</span>
    <span class="local-status"><span aria-hidden="true"></span><span id="health-text">{{ nav.healthText }}</span></span>
  `
  };
  var drawerApp = null;
  var topbarApp = null;
  var shellMounted = false;
  var topbarResizeObserver = null;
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
    topbarResizeObserver == null ? void 0 : topbarResizeObserver.disconnect();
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
    get mounted() {
      return shellMounted;
    },
    state,
    getState() {
      return __spreadValues({}, state);
    },
    setState(patch) {
      Object.assign(state, patch || {});
      syncChrome();
    },
    openNav() {
      this.setState({ drawerOpen: true });
    },
    closeNav() {
      this.setState({ drawerOpen: false });
    },
    isNavOpen() {
      return Boolean(state.drawerOpen);
    },
    onNavigate(handler) {
      handlers.navigate = handler;
    },
    onBusinessDayChange(handler) {
      handlers.businessDayChange = handler;
    },
    onStationChange(handler) {
      handlers.stationChange = handler;
    },
    mount: mountShell
  };
  mountShell();
})();
