(() => {
  // frontend/api.js
  (function attachPetrolStationAPI(root) {
    "use strict";
    var DOC = root.document || null;
    function ApiError(message, init) {
      Error.call(this, message);
      this.name = "ApiError";
      this.message = String(message || "");
      var options = init || {};
      this.status = options.status || 0;
      this.statusText = options.statusText || "";
      this.detail = options.detail !== void 0 ? options.detail : null;
      this.url = options.url || "";
      if (Error.captureStackTrace) Error.captureStackTrace(this, ApiError);
    }
    ApiError.prototype = Object.create(Error.prototype);
    ApiError.prototype.constructor = ApiError;
    function makeTimeoutError(url, timeoutMs) {
      var error = new Error(`\u8BF7\u6C42\u8D85\u65F6\uFF08${timeoutMs}ms\uFF09\uFF1A${url}`);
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
    function currentStationName() {
      var bridge = root.PetrolAppBridge || {};
      var getName = bridge.getStationName;
      if (typeof getName !== "function") return "";
      try {
        return getName() || "";
      } catch (e) {
        return "";
      }
    }
    function stationHeaders(extra, stationNameOverride) {
      var headers = new root.Headers(extra || {});
      var station = stationNameOverride === void 0 ? currentStationName() : stationNameOverride;
      if (station && !headers.has("X-Station")) {
        headers.set("X-Station", encodeURIComponent(station));
      }
      return headers;
    }
    function buildLink(callerSignal, timeoutMs) {
      var hasAbortController = typeof root.AbortController === "function";
      if (!timeoutMs || !hasAbortController) {
        return { signal: callerSignal, cancel() {
        }, isTimedOut: () => false };
      }
      var controller = new root.AbortController();
      var cause = null;
      var timer = null;
      var onCallerAbort = null;
      function abortAs(nextCause) {
        if (cause) return;
        cause = nextCause;
        if (timer) {
          root.clearTimeout(timer);
          timer = null;
        }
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
          if (timer) {
            root.clearTimeout(timer);
            timer = null;
          }
          if (callerSignal && onCallerAbort) callerSignal.removeEventListener("abort", onCallerAbort);
        },
        isTimedOut: () => cause === "timeout"
      };
    }
    function messageFromDetail(detail, fallback) {
      if (detail && typeof detail === "object") {
        if (typeof detail.message === "string" && detail.message) return detail.message;
        try {
          return JSON.stringify(detail);
        } catch (e) {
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
        if (isAbortError(error) || isTimeoutError(error)) throw error;
      }
      return new ApiError(messageFromDetail(detail, fallback), {
        status: response.status,
        statusText: response.statusText || "",
        detail,
        url
      });
    }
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
    async function request(url, options) {
      var opts = options || {};
      var timeoutMs = Number(opts.timeout) || 0;
      var link = buildLink(opts.signal, timeoutMs);
      try {
        var response = await root.fetch(url, fetchInit(opts, stationHeaders(opts.headers, opts.stationName), link.signal));
        if (!response.ok) {
          var fallback = typeof opts.fallback === "string" && opts.fallback ? opts.fallback : `${response.status} ${response.statusText}`.trim();
          throw await errorFromResponse(url, response, fallback);
        }
        if (response.status === 204) return null;
        var contentType = "";
        try {
          contentType = response.headers && typeof response.headers.get === "function" ? response.headers.get("content-type") || "" : "";
        } catch (e) {
          contentType = "";
        }
        var text = await response.text();
        if (text.trim() === "") return null;
        if (contentType.indexOf("json") !== -1) return JSON.parse(text);
        return text;
      } catch (error) {
        if (isAbortError(error) && link.isTimedOut()) throw makeTimeoutError(url, timeoutMs);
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
        } catch (e) {
          return star[1].trim().replace(/["']/g, "");
        }
      }
      var plain = disposition.match(/filename\s*=\s*"?([^";]+)"?/);
      return plain ? plain[1].trim() : "";
    }
    async function download(url, options) {
      var opts = options || {};
      var timeoutMs = Number(opts.timeout) || 0;
      var link = buildLink(opts.signal, timeoutMs);
      try {
        var response = await root.fetch(url, fetchInit(opts, stationHeaders(opts.headers, opts.stationName), link.signal));
        if (!response.ok) {
          var fallback = typeof opts.fallback === "string" && opts.fallback ? opts.fallback : `\u4E0B\u8F7D\u5931\u8D25\uFF08${response.status}\uFF09`;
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
    root.PetrolStationAPI = {
      ApiError,
      request,
      download,
      stationHeaders,
      currentStationName,
      isAbortError,
      isTimeoutError
    };
  })(typeof window !== "undefined" ? window : globalThis);
})();
