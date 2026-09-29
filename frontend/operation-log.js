
import { reactive } from "vue";
const panelState = reactive({ items: [] });

export const OperationLog = {
  data: () => panelState,
  methods: {
    render(items) { this.items = Array.isArray(items) ? items : []; },
    prepend(item) { this.items.unshift(item); },
  },
  template: `
    <div v-if="!items.length" class="empty-state"><strong>暂无操作记录</strong><span>文件上传、报表生成等关键动作会记录在这里。</span></div>
    <template v-else><div v-for="(item, index) in items" :key="item.key || index"><strong>{{ item.title }}</strong><span>{{ item.detail }}</span></div></template>
  `,
};
export const PetrolOperationLog = { render: function(items) { panelState.items = Array.isArray(items) ? items : []; },
prepend: function(item) { panelState.items.unshift(item); } };
