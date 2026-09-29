export const CustomerFollowupSummary = {
  props: ["model"],
  template: `
    <section class="customer-followup-summary">
      <strong>最近跟进</strong>
      <template v-if="model.hasFollowup">
        <span>{{ model.label }} · {{ model.createdAt }}</span>
        <p>{{ model.note }}</p>
      </template>
      <span v-else>暂无跟进记录，可使用上方操作开始记录。</span>
    </section>
  `,
};
