import { shallowReactive, ref, onMounted, onBeforeUnmount, nextTick } from "vue";

const decisions = shallowReactive([]);
let sequence = 0;
export function requestDecision(options) {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  const previousFocus = typeof document !== "undefined" ? document.activeElement : null;
  const entry = { ...options, id: ++sequence, finish(choice) {
    const index = decisions.indexOf(entry);
    if (index < 0) return;
    decisions.splice(index, 1);
    resolve(choice);
    nextTick(() => { if (previousFocus?.isConnected) previousFocus.focus(); });
  } };
  decisions.push(entry);
  return { promise, finish: entry.finish };
}
const DecisionDialog = {
  props: ["decision"],
  setup(props) {
    const dialog = ref(null);
    onMounted(() => {
      dialog.value.showModal();
      const buttons = dialog.value.querySelectorAll("button");
      buttons[props.decision.focusLast ? buttons.length - 1 : 0]?.focus();
    });
    onBeforeUnmount(() => dialog.value?.close());
    return { dialog };
  },
  template: `<dialog ref="dialog" :class="decision.className" :aria-labelledby="'decision-title-' + decision.id" @cancel.prevent="decision.finish(decision.cancel)">
    <h2 :id="'decision-title-' + decision.id">{{ decision.title }}</h2><p>{{ decision.text }}</p>
    <p v-if="decision.note" class="workflow-price-detail-note">{{ decision.note }}</p>
    <div :class="decision.actionsClass"><button v-for="button in decision.buttons" :key="button.value" type="button" :class="button.className" @click="decision.finish(button.value)">{{ button.label }}</button></div>
  </dialog>`,
};
export const DecisionDialogs = { components: { DecisionDialog }, setup: () => ({ decisions }), template: `<DecisionDialog v-for="decision in decisions" :key="decision.id" :decision="decision" />` };
