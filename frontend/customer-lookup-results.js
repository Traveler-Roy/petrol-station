
import { reactive } from "vue";
const models = reactive({});

export const CustomerLookupResults = {
  props: ["targetId"],
  computed: { current() { return models[this.targetId] || { hidden: true, items: [] }; } },


  methods: {

    activate(item) {
      const handler = this.current && this.current.onSelect;
      if (typeof handler === "function" && item && item.selectable) handler(item.customerId);
    },
  },
  template: `
    <template v-if="!current.hidden">
      <div v-if="!current.items.length" class="analytics-customer-empty empty-state"><strong>{{ current.emptyMessage }}</strong></div>
      <template v-else>
        <template v-for="item in current.items" :key="item.key">
          <button v-if="item.selectable" type="button" class="customer-lookup-result" @click="activate(item)"><div class="customer-lookup-identity"><strong>{{ item.identity }}</strong><span>{{ item.contact }}</span></div><p>{{ item.facts }}</p></button>
          <article v-else class="customer-lookup-result"><div class="customer-lookup-identity"><strong>{{ item.identity }}</strong><span>{{ item.contact }}</span></div><p>{{ item.facts }}</p></article>
        </template>
      </template>
    </template>
  `,
};
export const PetrolCustomerLookupResults = { render(targetId, model) { models[targetId] = model; return true; }, clear(targetId) { delete models[targetId]; return true; }, dispose(targetId) { delete models[targetId]; return true; } };
