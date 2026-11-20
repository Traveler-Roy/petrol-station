import { PetrolAppBridge } from "./app-context.js";
// 统一前端 API 访问层：主界面 app.js 与报表预览 bundle 共用同一实现。
// 站点身份只来自本标签页已生效的站点状态（PetrolAppBridge.getStationName），
// 不读取其他标签页，也绝不读取站点下拉框的暂选值。
export const PetrolStationAPI = (function attachPetrolStationAPI(root) {
  "use strict";

  var DOC = root.document || null;

  function ApiError(message, init) {
    Error.call(this, message);
    this.name = "ApiError";
    this.message = String(message || "");
    var options = init || {};
    this.status = options.status || 0;
    this.statusText = options.statusText || "";
    this.detail = options.detail !== undefined ? options.detail : null;
    this.url = options.url || "";
    if (Error.captureStackTrace) Error.captureStackTrace(this, ApiError);
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  function makeTimeoutError(url, timeoutMs) {
    var error = new Error(`请求超时（${timeoutMs}ms），如已提交写入，结果待确认，请刷新查询后再操作：${url}`);
    error.name = "TimeoutError";
    error.url = url;
    error.timeout = timeoutMs;
    return error;
  }

  function isAbortError(error) {
    return Boolean(error) && error.name === "AbortError";
  }
  function isTimeoutError(error) {
    return Boolean(error) && error.name === "TimeoutError";
  }

  // 站点只从本标签页生效状态取；未加载时为空串，由服务端按当前配置安全读取。
  function currentStationName() {
    var bridge = PetrolAppBridge || {};
    var getName = bridge.getStationName;
    if (typeof getName !== "function") return "";
    try {
      return getName() || "";
    } catch {
      return "";
    }
  }

  function stationHeaders(extra, stationNameOverride) {
    var headers = new root.Headers(extra || {});
    var station = stationNameOverride === undefined ? currentStationName() : stationNameOverride;
    if (station && !headers.has("X-Station")) {
      headers.set("X-Station", encodeURIComponent(station));
    }
    return headers;
  }

  // 超时与调用方取消各自独立，且严格记录首个取消原因：
  // 调用方先取消 → 清除计时器并以 AbortError 上报；超时先到 → TimeoutError。
  function buildLink(callerSignal, timeoutMs) {
    var hasAbortController = typeof root.AbortController === "function";
    if (!timeoutMs || !hasAbortController) {
      return { signal: callerSignal, cancel() {}, isTimedOut: () => false };
    }
    var controller = new root.AbortController();
    var cause = null; // "caller" | "timeout"
    var timer = null;
    var onCallerAbort = null;
    function abortAs(nextCause) {
      if (cause) return; // 首个取消原因已定，后者不再改写
      cause = nextCause;
      if (timer) { root.clearTimeout(timer); timer = null; }
      controller.abort();
    }
    if (callerSignal) {
      if (callerSignal.aborted) {
        abortAs("caller");
      } else {
        onCallerAbort = () => abortAs("caller");
        callerSignal.addEventListener("abort", onCallerAbort);
      }
    }
    timer = root.setTimeout(() => abortAs("timeout"), timeoutMs);
    return {
      signal: controller.signal,
      cancel() {
        if (timer) { root.clearTimeout(timer); timer = null; }
        if (callerSignal && onCallerAbort) callerSignal.removeEventListener("abort", onCallerAbort);
      },
      isTimedOut: () => cause === "timeout",
    };
  }

  // 保留后端原始错误详情：detail 为对象时取其 message（如 409 revision_conflict），
  // detail 为字符串时原样使用；只有完全没有 detail 时才退回 fallback。
  function messageFromDetail(detail, fallback) {
    if (detail && typeof detail === "object") {
      if (typeof detail.message === "string" && detail.message) return detail.message;
      try {
        return JSON.stringify(detail);
      } catch {
        return fallback;
      }
    }
    if (typeof detail === "string" && detail) return detail;
    return fallback;
  }

  async function errorFromResponse(url, response, fallback) {
    var detail = null;
    try {
      var body = await response.json();
      if (body && typeof body === "object" && "detail" in body) detail = body.detail;
    } catch (error) {
      // 错误体读取期间的超时/主动取消不得被吞：原样上抛，
      // 由外层转换成 TimeoutError 或调用方的 AbortError。
      if (isAbortError(error) || isTimeoutError(error)) throw error;
      // 非 JSON 错误体：退回 HTTP 状态描述
    }
    return new ApiError(messageFromDetail(detail, fallback), {
      status: response.status,
      statusText: response.statusText || "",
      detail: detail,
      url: url,
    });
  }

  // 透传调用方全部 fetch 选项（cache/redirect/mode/referrerPolicy 等 RequestInit），
  // 仅注入站点头与链路 signal，并剥离本模块自有选项。
  function fetchInit(opts, headers, signal) {
    var init = Object.assign({}, opts);
    delete init.timeout;
    delete init.fallback;
    delete init.filename;
    delete init.stationName;
    delete init.shouldDownload;
    init.headers = headers;
    init.signal = signal;
    return init;
  }

  let saveSequence = 0;
  function newSaveRequestId() {
    if (typeof root.crypto?.randomUUID === 'function') return root.crypto.randomUUID();
    if (typeof root.crypto?.getRandomValues === 'function') {
      const bytes = new Uint8Array(16); root.crypto.getRandomValues(bytes);
      return 'save-' + Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
    }
    return 'save-' + Date.now().toString(36) + '-' + (++saveSequence).toString(36) + '-' +
      Math.random().toString(36).slice(2) + '-' + Math.random().toString(36).slice(2);
  }

  const uncertainSaves = new Map();
  function receiptSave(url,method) {
    return ['POST','PUT'].includes(method) && (url==='/api/financial-maintenance/save' ||
      /^\/api\/business-days\/[^/]+\/(daily-prices|daily-returns|financial-facts|refund-events(?:\/[^/]+)?|supplements\/[^/]+)$/.test(url) ||
      /^\/api\/shifts\/[^/]+\/(draft|handover|takeover|return|confirm-tank-closing)$/.test(url) ||
      /^\/api\/(settlement-channels|refund-evidence)\/[^/]+$/.test(url));
  }
  let historyUnlockHandler = null;
  async function requestWithUnlock(url, options) {
    const method = String(options.method || 'GET').toUpperCase();
    if (!historyUnlockHandler || !['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
      return requestOnce(url, options);
    }
    const originalStation = currentStationName();
    const pinned = { ...options, stationName: options.stationName ?? originalStation };
    try {
      return await requestOnce(url, pinned);
    } catch (error) {
      const detail = error.detail;
      if (error.status !== 409 || detail?.code !== 'business_date_read_only' ||
          !detail.locked_dates?.length || !detail.locked_dates.every(day =>
            detail.read_only_reasons?.[day] === 'outside_30_day_window')) throw error;
      const current = () => !options.signal?.aborted && currentStationName() === originalStation;
      if (!current() || !await historyUnlockHandler(detail.locked_dates, current) || !current()) {
        throw new ApiError('本次操作已取消，数据未写入。', { status: 409, url, detail: { code: 'operation_cancelled' } });
      }
      return requestOnce(url, pinned);
    }
  }

  async function request(url,options) {
    const opts=options||{}, method=String(opts.method||'GET').toUpperCase();
    if(!receiptSave(url,method))return requestWithUnlock(url,opts);
    const headers=stationHeaders(opts.headers,opts.stationName);
    const identity=JSON.stringify([headers.get('X-Station'),method,url,opts.body]);
    let key=uncertainSaves.get(identity);
    if(!key){key=newSaveRequestId();uncertainSaves.set(identity,key);}
    headers.set('X-Save-Request',key);
    const send=()=>requestWithUnlock(url,{...opts,headers});
    try {
      let result;
      try {result=await send();}
      catch(error){if((error.status>=400&&error.status<500)||opts.signal?.aborted)throw error;result=await send();}
      uncertainSaves.delete(identity);return result;
    } catch(error){
      if(error.status>=400&&error.status<500)uncertainSaves.delete(identity);
      throw error;
    }
  }

  const diagnosticEvents = [];
  let diagnosticRelease = {};
  function recordDiagnostic(event) {
    // Fixed schema: never copy request bodies, server detail, URLs or station names.
    const safe = {time:new Date().toISOString(), request_id:event.request_id || '',
      outcome:event.outcome || '', status:Number(event.status)||0};
    diagnosticEvents.push(safe);
    if(diagnosticEvents.length>100)diagnosticEvents.shift();
  }
  function diagnosticSnapshot() { return {release:{...diagnosticRelease}, browser:root.navigator?.userAgent || '',
    capabilities:{randomUUID:typeof root.crypto?.randomUUID==='function',bigInt:typeof BigInt==='function'},
    events:diagnosticEvents.map(event=>({...event}))}; }
  function exportDiagnostics() {
    const blob=new Blob([JSON.stringify(diagnosticSnapshot(),null,2)],{type:'application/json'});
    const url=root.URL.createObjectURL(blob), node=DOC.createElement('a');
    node.href=url;node.download='petrol-save-diagnostics.json';DOC.body.append(node);node.click();node.remove();
    root.setTimeout(()=>root.URL.revokeObjectURL(url),0);
  }
  async function requestOnce(url, options) {
    var opts = options || {};
    var timeoutMs = opts.timeout === undefined ? (/\/api\/(?:.*\/(?:import|validate|commit|preview|generate)|settings\/rebuild-order-business-days|system\/create-full-backup|reports\/(?:file|download))/.test(url) ? 300000 : 30000) : Number(opts.timeout) || 0;
    // 超时覆盖整个请求生命周期：等待响应头、错误详情解析、成功响应体解析。
    var link = buildLink(opts.signal, timeoutMs);
    var headers=stationHeaders(opts.headers,opts.stationName);
    var traceId=headers.get('X-Diagnostic-ID') || headers.get('X-Save-Request') || newSaveRequestId();
    headers.set('X-Diagnostic-ID',traceId);
    try {
      var response = await root.fetch(url, fetchInit(opts, headers, link.signal));
      if (!response.ok) {
        var fallback = typeof opts.fallback === "string" && opts.fallback
          ? opts.fallback
          : `${response.status} ${response.statusText}`.trim();
        throw await errorFromResponse(url, response, fallback);
      }
      recordDiagnostic({request_id:traceId,status:response.status,outcome:'response_received'});
      if (response.status === 204) return null;
      var contentType = "";
      try {
        contentType = response.headers && typeof response.headers.get === "function" ? response.headers.get("content-type") || "" : "";
      } catch {
        contentType = "";
      }
      var text = await response.text();
      if (text.trim() === "") return null;
      if (contentType.indexOf("json") !== -1) {
        const value=JSON.parse(text);
        if(url==='/api/health')diagnosticRelease={version:value.version,build_id:value.build_id};
        return value;
      }
      return text;
    } catch (error) {
      if (isAbortError(error) && link.isTimedOut()) error = makeTimeoutError(url, timeoutMs);
      error.requestId=traceId;
      recordDiagnostic({request_id:traceId,status:error.status,outcome:'request_error'});
      throw error;
    } finally {
      link.cancel();
    }
  }

  function filenameFromDisposition(headers) {
    if (!headers || typeof headers.get !== "function") return "";
    var disposition = headers.get("content-disposition") || "";
    if (!disposition) return "";
    var star = disposition.match(/filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)/);
    if (star) {
      try {
        return decodeURIComponent(star[1].trim().replace(/["']/g, ""));
      } catch {
        return star[1].trim().replace(/["']/g, "");
      }
    }
    var plain = disposition.match(/filename\s*=\s*"?([^";]+)"?/);
    return plain ? plain[1].trim() : "";
  }

  // 下载必须带站点头走同一通道；普通 <a href> 无法携带 X-Station，不允许绕过。
  async function download(url, options) {
    var opts = options || {};
    var timeoutMs = opts.timeout === undefined ? 300000 : Number(opts.timeout) || 0;
    // 超时同样覆盖整个下载：等待响应头与文件体读取。
    var link = buildLink(opts.signal, timeoutMs);
    try {
      var response = await root.fetch(url, fetchInit(opts, stationHeaders(opts.headers, opts.stationName), link.signal));
      if (!response.ok) {
        var fallback = typeof opts.fallback === "string" && opts.fallback
          ? opts.fallback
          : `下载失败（${response.status}）`;
        throw await errorFromResponse(url, response, fallback);
      }
      var blob = await response.blob();
      var filename = opts.filename || filenameFromDisposition(response.headers) || "";
      if (typeof opts.shouldDownload === "function" && !opts.shouldDownload()) {
        return { blob, filename, cancelled: true };
      }
      var objectUrl = root.URL.createObjectURL(blob);
      var linkNode = DOC.createElement("a");
      linkNode.href = objectUrl;
      // 强制按下载处理，避免浏览器把当前标签导航到文件接口地址
      linkNode.download = filename;
      linkNode.rel = "noopener";
      linkNode.hidden = true;
      DOC.body.append(linkNode);
      linkNode.click();
      linkNode.remove();
      root.setTimeout(() => root.URL.revokeObjectURL(objectUrl), 0);
      return { blob, filename, objectUrl };
    } catch (error) {
      if (isAbortError(error) && link.isTimedOut()) throw makeTimeoutError(url, timeoutMs);
      throw error;
    } finally {
      link.cancel();
    }
  }

  return {
    setHistoryUnlockHandler(handler) { historyUnlockHandler = handler; },
    recordDiagnostic, diagnosticSnapshot, exportDiagnostics,
    ApiError,
    newSaveRequestId,
    request,
    download,
    stationHeaders,
    currentStationName,
    isAbortError,
    isTimeoutError,
  };
})(typeof window !== "undefined" ? window : globalThis);
