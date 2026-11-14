import { PetrolStationAPI } from './api.js';
// A live connection survives background-tab timer throttling. Closing a page
// releases it; refresh and back/forward navigation reconnect within the grace.
export function startDesktopSession() {
  let connection;
  let clientId;
  const connect = () => {
    if (!connection) {
      clientId = PetrolStationAPI.newSaveRequestId();
      connection = new EventSource("/api/desktop/session?client_id=" + clientId);
    }
  };
  window.addEventListener("pagehide", () => {
    connection?.close();
    connection = null;
    if (clientId) {
      // Notify only after navigation really proceeds. beforeunload may be
      // cancelled, and must keep the existing page's lease alive.
      const url = "/api/desktop/session/" + clientId + "/close";
      if (!navigator.sendBeacon(url)) fetch(url, { method: "POST", keepalive: true }).catch(() => {});
      clientId = null;
    }
  });
  window.addEventListener("pageshow", connect);
  connect();
}
