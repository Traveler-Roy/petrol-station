export const CustomerFollowupHistory = {
  props: ["items"],
  template: `
    <section class="customer-detail-card customer-followup-card">
      <div class="customer-card-heading"><h3>历史跟进</h3></div>
      <p class="customer-compact-empty">显示最近30条跟进，不受消费分析截止日限制。</p>
      <p v-if="!items.length" class="customer-compact-empty">暂无历史跟进记录。</p>
      <div v-else class="customer-followup-timeline">
        <article v-for="item in items" :key="item.key" class="customer-followup-row">
          <div><strong>{{ item.label }}</strong><time>{{ item.createdAt }}</time></div>
          <p>{{ item.note }}</p>
        </article>
      </div>
    </section>
  `,
};
