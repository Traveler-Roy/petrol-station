const { createApp } = window.PetrolVue || {};

const StationManagementList = {
  props: ["items"],
  template: `
    <article v-for="item in items" :key="item.name" class="station-manage-row">
      <div class="station-manage-main"><strong>{{ item.name }}</strong><span v-if="item.active" class="station-badge">当前</span><span>业务日 {{ item.businessDayCount }} 天</span></div>
      <button type="button" class="ghost-button danger" :data-delete-station="item.name" :disabled="item.active" :title="item.active ? '当前站点不可删除' : null">删除</button>
    </article>
  `,
};

let app = null;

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
  },
};
