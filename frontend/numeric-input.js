import { validNumericDraft } from './report-cell-input.js';

// Delegation also covers controls mounted later by Vue and Tabulator.
// Worksheet cells already validate against their own field descriptors.
export function installNumericInputs(root) {
  const lastValue = new WeakMap();
  const selector = 'input:is([inputmode="decimal"],[inputmode="numeric"],[type="number"]):not(.sheet-cell-input)';
  const field = event => event.target?.matches?.(selector) && event.target;
  function valid(input, value) {
    const integer = input.inputMode === 'numeric' || (input.type === 'number' && (!input.step || input.step === '1'));
    const signed = input.dataset.signed === 'true' || Number(input.min) < 0;
    if (!validNumericDraft(value, {format: integer ? 'count' : 'volume', allow_negative: signed})) return false;
    const places = input.dataset.decimals ?? (input.step?.includes('.') ? input.step.split('.')[1].length : null);
    return places == null || (value.split('.')[1]?.length || 0) <= Number(places);
  }
  root.addEventListener('focusin', event => {
    const input = field(event);
    if (input) lastValue.set(input, input.value);
  }, true);
  function checkInsertion(event, text) {
    const input = field(event);
    if (!input || text == null || event.isComposing) return;
    if (valid(input, input.value)) lastValue.set(input, input.value);
    // Native number controls don't expose their selection. Validate the
    // insertion here and the entire resulting value in the input handler.
    const candidate = input.selectionStart == null ? text :
      input.value.slice(0, input.selectionStart) + text + input.value.slice(input.selectionEnd);
    if (!valid(input, candidate)) event.preventDefault();
  }
  root.addEventListener('paste', event => checkInsertion(event, event.clipboardData?.getData('text')), true);
  root.addEventListener('beforeinput', event => checkInsertion(event, event.data), true);
  function validate(event) {
    const input = field(event);
    if (!input || event.isComposing) return;
    if (valid(input, input.value)) lastValue.set(input, input.value);
    else input.value = lastValue.get(input) ?? '';
  }
  root.addEventListener('input', validate, true);
  root.addEventListener('compositionend', validate, true);
}
