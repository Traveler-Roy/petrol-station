const { createApp } = window.PetrolVue || {};

const OperationLog = {
  data() { return { items: [] }; },
  methods: {
    render(items) { this.items = Array.isArray(items) ? items : []; },
    prepend(item) { this.items.unshift(item); },
  },
  template: `
    <div v-if="!items.length" class="empty-state"><strong>暂无操作记录</strong><span>文件上传、报表生成等关键动作会记录在这里。</span></div>
    <template v-else><div v-for="(item, index) in items" :key="item.key || index"><strong>{{ item.title }}</strong><span>{{ item.detail }}</span></div></template>
  `,
};

let instance = null;

function mount() {
  const target = document.getElementById("operation-log");
  if (!target || instance || !createApp) return;
  target.textContent = "";
  instance = createApp(OperationLog).mount(target);
}

window.PetrolOperationLog = {
  render(items) { mount(); if (instance) instance.render(items); },
  prepend(item) { mount(); if (instance) instance.prepend(item); },
};
