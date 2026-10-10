import { HelpPage } from "../help-page.js";
import { navigation } from "../navigation.js";
import template from "./help.html";
export const HelpView = { components: { HelpPage }, setup: () => ({ navigation }), template };
