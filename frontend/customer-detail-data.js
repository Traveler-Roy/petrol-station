export const DetailRows = {
  props: ["title", "rows", "className"],
  template: `
    <section :class="['customer-detail-card', className]">
      <div class="customer-card-heading"><h3>{{ title }}</h3></div>
      <div :class="className === 'customer-key-data' ? 'customer-key-grid' : ''">
        <div v-for="row in rows" :key="row.label" class="analytics-detail-row">
          <span>{{ row.label }}</span><strong>{{ row.value }}</strong>
        </div>
      </div>
    </section>
  `,
};

export const ScoreNote = {
  props: ["text"],
  template: `<section class="customer-detail-card customer-score-note"><div class="customer-card-heading"><h3>评分说明</h3></div><p>{{ text }}</p></section>`,
};
