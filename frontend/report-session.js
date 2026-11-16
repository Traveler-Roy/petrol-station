// Lifetime of one mounted report editor. No document values live here.
export function createReportSession(getIdentity) {
  let generation = 0, inFlight = null;
  function capture() { return {generation, ...getIdentity()}; }
  function isCurrent(context) {
    const current = getIdentity();
    return context.generation === generation && context.date === current.date && context.station === current.station;
  }
  return {
    capture, isCurrent,
    get inFlight() { return inFlight; },
    start(context) { inFlight = context; },
    startIfIdle(context) { inFlight ||= context; },
    finish(context) { if (inFlight === context) inFlight = null; },
    invalidate() { generation += 1; },
    reset() { generation += 1; inFlight = null; },
  };
}
