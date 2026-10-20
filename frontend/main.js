import { startDesktopSession } from "./desktop-session.js";
import { startApplication } from "./component-host.js";
startDesktopSession();
startApplication();
import("./page-entry.js");
