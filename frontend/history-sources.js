import { dateReadOnly } from './business-date-permissions.js';
import { uiActionMixin } from "./ui-actions.js";

import { reactive } from "vue";
const panelState = reactive({ model: null });
export const HistorySources = {
  mixins: [uiActionMixin],
  data: () => panelState,
  computed: { readOnly() { return this.model?.permissions ? dateReadOnly(this.model.permissions) : this.model?.readOnly; } },
  methods: { render(model) { this.model = model || null; } },
  template: `<p v-if="readOnly" role="status">该历史日期只读，来源文件保留查询。</p><div v-if="model && model.empty" class="empty-state"><strong>没有来源文件记录</strong><span>该业务日尚未保存可追溯的导入批次。</span></div><article v-else v-for="item in (model && model.items) || []" :key="item.id" class="history-source-row"><div><span class="kind-badge" :class="item.shift ? 'shift-report' : 'order'">{{ item.shift ? '班报' : '订单' }}</span><strong>{{ item.name }}</strong><span>{{ item.meta }}</span></div><button type="button" class="text-button danger" :disabled="readOnly" :data-history-delete-source="item.id" @click="runAction($event)">删除错误文件</button></article>`,
};
export const PetrolHistorySources = { render: function(model) { panelState.model = model || null; } };
