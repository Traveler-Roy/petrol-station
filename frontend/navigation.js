import { reactive } from "vue";

export const views = new Set(["today", "report-preview", "analytics", "customer-analysis", "history", "settings", "help"]);
export const navigation = reactive({ view: "today" });
export function requestedView() {
  const candidate = location.hash.slice(1);
  return views.has(candidate) ? candidate : "today";
}
export function commitView(value) {
  navigation.view = views.has(value) ? value : "today";
  history.replaceState(null, "", "#" + navigation.view);
}
export function installNavigation(navigate) {
  window.addEventListener("hashchange", async () => {
    if (await navigate(requestedView()) === false) commitView(navigation.view);
  });
}
