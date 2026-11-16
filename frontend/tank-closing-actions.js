import {ref, computed, watch} from 'vue';
import {PetrolStationAPI} from './api.js';

// Confirmation and explicit prior-day reads; applying cells remains an editor adapter.
export function createTankClosingActions({tankRows, selectedDate, stationName, reportSheet, busy, readOnly, hasUnsaved, shiftRevision, error, errorStage, successNotice, commitActiveEditor, clearOperationError, applySheetLegacy, reportSession, api=PetrolStationAPI, confirm=message=>window.confirm(message)}) {
  const captureSaveContext=reportSession.capture, isCurrentSaveContext=reportSession.isCurrent;
    const tankReadNotice = ref('');
    const tankConfirmNotice = ref('');
    const tankConfirmProblem = ref(false);
    const tankValidationShown = ref(false);
    const tankClosingMissing = computed(() => tankRows.value.flatMap((row,index) =>
      [['closing_total_height','交班油水总高'],['closing_liters','交班净油升数']]
        .filter(([field]) => row[field] == null || String(row[field]).trim() === '')
        .map(([field,label]) => ({key:`tank.${index}.${field}`,label:`${row.tank_no}号罐·${row.oil}：${label}`}))));
    function resetTankNotices() {
      tankReadNotice.value=''; tankConfirmNotice.value=''; tankConfirmProblem.value=false; tankValidationShown.value=false;
    }
    watch(() => [selectedDate.value, stationName.value], resetTankNotices);
    watch(() => JSON.stringify(tankRows.value.map(row=>[row.closing_total_height,row.closing_liters])), () => {
      tankConfirmNotice.value=''; tankConfirmProblem.value=false;
    });
    async function locateTankClosing(key) {
      await reportSheet.value?.focusTarget(target=>target.group==='legacy' && target.field===key);
    }
    async function confirmTankClosing() {
      if (busy.value || readOnly.value || !(await commitActiveEditor())) return;
      if (['confirm','confirm-blocked','confirm-pending'].includes(errorStage.value)) clearOperationError();
      tankConfirmNotice.value=''; tankConfirmProblem.value=false;
      tankValidationShown.value=true;
      if (tankClosingMissing.value.length || hasUnsaved.value) return;
      if (!confirm('确认五个油罐的交班油水总高和净油升数无误？确认后可作为次日接班依据。')) return;
      const context = captureSaveContext();
      busy.value = true; reportSession.start(context);
      try {
        const result = await api.request(`/api/shifts/${encodeURIComponent(context.date)}/confirm-tank-closing`, {
          method: 'POST', stationName: context.station,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ payload: {}, expected_revision: shiftRevision.value }),
        });
        if (isCurrentSaveContext(context)) {
          shiftRevision.value = result.revision;
          clearOperationError(); tankValidationShown.value=false;
          tankConfirmNotice.value=successNotice.value='本日交班读数已确认，可用于次日接班。修改交班读数并保存后，需要重新确认。';
        }
      } catch (caught) { if (isCurrentSaveContext(context)) { tankValidationShown.value=false; tankConfirmProblem.value=true;
          const rejected=caught.status >= 400 && caught.status < 500;
          errorStage.value=rejected ? 'confirm-blocked' : 'confirm-pending';
          error.value=tankConfirmNotice.value=(rejected ? '尚不能确认本日交班：' : '交班确认结果待核对，请重试确认；已保存的数据不受影响。原因：') + (caught?.message || '请求异常') + (caught?.requestId ? `（诊断编号：${caught.requestId}）` : ''); } }
      finally { reportSession.finish(context); if (isCurrentSaveContext(context)) busy.value = false; }
    }
    async function readPreviousTankClosing() {
      if (busy.value || readOnly.value || !(await commitActiveEditor())) return;
      const context = captureSaveContext();
      busy.value = true;
      let result;
      tankReadNotice.value='';
      try {
        result = await api.request(`/api/shifts/${encodeURIComponent(context.date)}/previous-closing`, { stationName: context.station });
      } catch (caught) { if (isCurrentSaveContext(context)) { errorStage.value = 'read'; error.value = tankReadNotice.value = '未读取到前日交班，当前修改不变。' + (caught?.message || '请稍后重试。'); } return; }
      finally { if (isCurrentSaveContext(context)) busy.value = false; }
      if (!isCurrentSaveContext(context)) return;
      if (!result.confirmed) { tankReadNotice.value = `${result.business_date} 没有已确认的交班读数，请先打开该日油交接班表保存并确认。`; return; }
      if (!confirm(`将 ${result.business_date} 已确认的交班油高和升数填入本日接班栏，替换这两列现有值；其他读数不变。可以撤销，保存后生效。是否继续？`)) return;
      for (const [index, row] of tankRows.value.entries()) {
        const prior = result.tank_rows.find(r => r.tank_no === row.tank_no && r.oil === row.oil);
        if (!prior) continue;
        for (const field of ['opening_total_height', 'opening_liters']) {
          if (prior[field] != null) applySheetLegacy(`tank.${index}.${field}`, String(prior[field]));
        }
      }
      if (['read','confirm','confirm-blocked','confirm-pending'].includes(errorStage.value)) clearOperationError();
      tankReadNotice.value=successNotice.value='前日交班数据已填入本日接班栏；无需点击“确认本日交班读数”。';
    }
  return {tankReadNotice, tankConfirmNotice, tankConfirmProblem, tankValidationShown, tankClosingMissing, resetTankNotices, locateTankClosing, confirmTankClosing, readPreviousTankClosing};
}
