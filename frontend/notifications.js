
import { reactive } from "vue";

const notices = reactive([]);
let sequence = 0;
export function notify(kind, message) {
  const id = ++sequence;
  notices.push({ id, kind: kind || "info", message: String(message || "") });
  while (notices.length > 3) notices.shift();
  setTimeout(() => {
    const index = notices.findIndex((notice) => notice.id === id);
    if (index !== -1) notices.splice(index, 1);
  }, 3500);
}

export const ToastRegion = {
  setup: () => ({ notices, icons: { success: "✓", error: "✕", warning: "!", info: "i" } }),
  template: `<Teleport to="body"><div id="toast-root" class="toast-root" role="status" aria-live="polite"><div v-for="notice in notices" :key="notice.id" class="toast" :class="notice.kind"><span class="toast-icon" aria-hidden="true">{{ icons[notice.kind] || icons.info }}</span><span class="toast-text">{{ notice.message }}</span></div></div></Teleport>`,
};
