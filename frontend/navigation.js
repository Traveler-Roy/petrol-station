import { reactive } from "vue";

export const views = new Set(["today", "sales-workbench", "report-preview", "analytics", "customer-analysis", "history", "settings", "help"]);
export const navigation = reactive({ view: "today", traversing: false });
const entryKey = "petrolNavigationIndex";
let committed = 0;
let cursor = 0;
let installed = false;
let movement = null;

export function requestedView() {
  const candidate = location.hash.slice(1);
  return views.has(candidate) ? candidate : "today";
}
export function commitView(value, updateUrl = true) {
  const target = views.has(value) ? value : "today";
  navigation.view = target;
  if (!updateUrl) return;
  if (location.hash === "#" + target) return;
  committed += 1;
  cursor = committed;
  history.pushState({ ...history.state, [entryKey]: committed }, "", "#" + target);
}

async function moveTo(index) {
  if (movement) await movement.promise;
  if (cursor === index) return;
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  movement = { index, promise, resolve };
  history.go(index - cursor);
  await promise;
}

export function installNavigation(navigate) {
  if (installed) return;
  installed = true;
  committed = Number.isInteger(history.state?.[entryKey]) ? history.state[entryKey] : 0;
  cursor = committed;
  history.replaceState({ ...history.state, [entryKey]: committed }, "", "#" + requestedView());
  window.addEventListener("popstate", async event => {
    const target = requestedView();
    cursor = Number.isInteger(event.state?.[entryKey]) ? event.state[entryKey] : cursor + 1;
    // Direct hash navigation also gets a position, so cancellation retains Forward.
    if (!Number.isInteger(event.state?.[entryKey])) {
      history.replaceState({ ...history.state, [entryKey]: cursor }, "", location.href);
    }
    if (movement) {
      if (cursor !== movement.index) {
        history.go(movement.index - cursor);
      } else {
        const done = movement.resolve;
        movement = null;
        done();
      }
      return;
    }
    if (navigation.traversing) {
      await moveTo(committed);
      return;
    }
    const destination = cursor;
    navigation.traversing = true;
    try {
      // Restore the committed URL before asking about drafts. Accepting later
      // traverses the existing entry; it must not push or replace that entry.
      await moveTo(committed);
      if (await navigate(target, false) !== false) {
        await moveTo(destination);
        committed = destination;
      }
    } finally {
      navigation.traversing = false;
    }
  });
}
