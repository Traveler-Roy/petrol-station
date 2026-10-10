import { reactive } from "vue";
// State owned by the settings page/controller, never a process-global store.
export const settingsState = reactive({ status: "读取本地站点配置中。", manageStatus: "", dataStatus: "数据目录位于本机，打包版默认在桌面 PetrolStationApp 文件夹。", backupBusy: false, newStationName: "", rebuildOpen: false, rebuildResult: "", form: { boundary: "08:00", density92: "", density95: "", density0: "", threshold: "", paymentMapping: "" } });

settingsState.stationSettings = null;

settingsState.stationConfigurationRevision = null;

settingsState.stationSettingsDirty = false;

settingsState.stationSettingsSaving = false;

settingsState.stationSettingsLoadEpoch = 0;

settingsState.stationListRequestEpoch = 0;

settingsState.stationListSnapshot = [];

settingsState.operationLogRequestEpoch = 0;

settingsState.rebuildBusinessDaysLastFocus = null;

settingsState.rebuildBusinessDaysBusy = false;

settingsState.rebuildBusinessDaysCompleted = false;
settingsState.rebuildSource = null;
settingsState.rebuildReason = '';


export const settingsActions = {};
