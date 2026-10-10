import { reactive } from "vue";
export const pendingActions = reactive({});
export const actionBusy = id => Boolean(pendingActions[id]);
// Vue controls invoke a registered use-case callback. The registry contains no
// page data and installs no document-wide click/input listeners.
const actions = new Map();
export function registerAction(selector, handler) { actions.set(selector, handler); }
export function runAction(event) {
  const control = event.currentTarget;
  for (const [selector, handler] of actions) {
    if (control.matches(selector)) return handler(event);
  }
}
export const uiActionMixin = { methods: { runAction, actionBusy } };
