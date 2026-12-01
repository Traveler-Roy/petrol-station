import { installNumericInputs } from './numeric-input.js';
import { startDesktopSession } from "./desktop-session.js";
import { startApplication } from "./component-host.js";
installNumericInputs(document);
startDesktopSession();
startApplication();
import("./page-entry.js");
