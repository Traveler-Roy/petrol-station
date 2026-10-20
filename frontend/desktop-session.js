// A live connection survives background-tab timer throttling. Closing a page
// releases it; refresh and back/forward navigation reconnect within the grace.
export function startDesktopSession() {
  let connection;
  const connect = () => {
    if (!connection) connection = new EventSource("/api/desktop/session");
  };
  window.addEventListener("pagehide", () => {
    connection?.close();
    connection = null;
  });
  window.addEventListener("pageshow", connect);
  connect();
}
