import { startDesktopSession } from "./desktop-session.js";
import { startApplication } from "./component-host.js";
import { prepareDataStartup } from "./data-startup.js";
startDesktopSession();
prepareDataStartup().then(() => {
  startApplication();
  import("./page-entry.js");
});
