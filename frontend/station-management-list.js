import { uiActionMixin } from "./ui-actions.js";

import { reactive } from "vue";
export const panelState = reactive({ items: [] });

export const StationManagementList = {
  data: () => panelState,
  mixins: [uiActionMixin],

  template: `
    <article v-for="item in items" :key="item.name" class="station-manage-row">
      <div class="station-manage-main"><strong>{{ item.name }}</strong><span v-if="item.active" class="station-badge">当前</span><span>业务日 {{ item.businessDayCount }} 天</span></div>
      <button type="button" class="ghost-button danger" :data-delete-station="item.name" :disabled="item.active" :title="item.active ? '当前站点不可删除' : null" @click="runAction($event)">删除</button>
    </article>
  `,
};
export const PetrolStationManagementList = { render(value) { panelState.items = value; return true; }, dispose() { panelState.items = []; } };
