import { PreviewBoundary } from "../preview-boundary.js";
import { navigation } from "../navigation.js";
import template from "./report-preview.html";
export const ReportPreviewView = { components: { PreviewBoundary }, setup: () => ({ navigation }), template };
