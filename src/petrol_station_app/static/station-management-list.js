var PetrolStationManagementListBundle = (() => {
  // frontend/station-management-list.js
  var { createApp } = window.PetrolVue || {};
  var StationManagementList = {
    props: ["items"],
    template: `
    <article v-for="item in items" :key="item.name" class="station-manage-row">
      <div class="station-manage-main"><strong>{{ item.name }}</strong><span v-if="item.active" class="station-badge">\u5F53\u524D</span><span>\u4E1A\u52A1\u65E5 {{ item.businessDayCount }} \u5929</span></div>
      <button type="button" class="ghost-button danger" :data-delete-station="item.name" :disabled="item.active" :title="item.active ? '\u5F53\u524D\u7AD9\u70B9\u4E0D\u53EF\u5220\u9664' : null">\u5220\u9664</button>
    </article>
  `
  };
  var app = null;
  window.PetrolStationManagementList = {
    render(items) {
      const target = document.getElementById("station-manage-list");
      if (!target || !createApp) return false;
      if (app) {
        app.unmount();
        app = null;
      }
      target.textContent = "";
      app = createApp(StationManagementList, { items: items || [] });
      app.mount(target);
      return true;
    }
  };
})();
