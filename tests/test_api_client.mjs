// 统一前端 API 访问层（frontend/api.js）行为测试。
// 覆盖：双标签站点隔离、未确认站点切换、409 错误详情、JSON/FormData/无内容、
// 超时与主动取消区分、带站点头下载与 Blob 清理。
import assert from 'node:assert/strict';
import { readFileSync } from './frontend-fixture-source.mjs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../frontend/api.js', import.meta.url), 'utf8');

// 每个“标签页”一个独立 vm 上下文：自己的 window/bridge/fetch 桩，
// 用来验证站点身份绝不跨标签页泄漏。
function makeTab(station, responder) {
  const requests = [];
  const createdUrls = [];
  const revokedUrls = [];
  const clicked = [];
  const window = {
    PetrolAppBridge: { getStationName: () => tab.station },
    AbortController,
    Headers,
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    clearTimeout: (handle) => clearTimeout(handle),
    URL: {
      createObjectURL: (blob) => { createdUrls.push(blob); return `blob:fake/${createdUrls.length}`; },
      revokeObjectURL: (url) => { revokedUrls.push(url); },
    },
    document: {
      getElementById: (id) => (id === 'station-select' ? { value: tab.dropdownValue } : null),
      createElement: () => {
        const link = { click: () => clicked.push(link), remove: () => {} };
        return link;
      },
      body: { append: () => {} },
    },
    fetch: async (url, options) => {
      requests.push({ url, options });
      const outcome = await responder(url, options);
      if (outcome instanceof Error) throw outcome;
      return outcome;
    },
  };
  const tab = { station, dropdownValue: '', window, requests, createdUrls, revokedUrls, clicked };
  const context = vm.createContext({ window, console, JSON });
  vm.runInContext(source, context);
  tab.api = window.PetrolStationAPI;
  return tab;
}

function jsonResponse(status, body, headers = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : status === 409 ? 'Conflict' : status === 404 ? 'Not Found' : 'Error',
    headers: new Headers({ 'content-type': 'application/json', ...headers }),
    json: async () => body,
    text: async () => JSON.stringify(body),
  };
}

function encoded(station) { return encodeURIComponent(station); }

async function rejectionOf(promise) {
  try {
    await promise;
  } catch (error) {
    return error;
  }
  return null;
}

test('每个标签页从本标签页生效状态取站点，互不串扰', async () => {
  const tabA = makeTab('甲站', async () => jsonResponse(200, { ok: true }));
  const tabB = makeTab('乙站', async () => jsonResponse(200, { ok: true }));
  await tabA.api.request('/api/health');
  await tabB.api.request('/api/health');
  assert.equal(tabA.requests[0].options.headers.get('X-Station'), encoded('甲站'));
  assert.equal(tabB.requests[0].options.headers.get('X-Station'), encoded('乙站'));
  // 模拟甲站切换获批后本地状态变化；乙站请求头不受影响。
  tabA.station = '丙站';
  await tabA.api.request('/api/health');
  await tabB.api.request('/api/health');
  assert.equal(tabA.requests[1].options.headers.get('X-Station'), encoded('丙站'));
  assert.equal(tabB.requests[1].options.headers.get('X-Station'), encoded('乙站'));
});

test('站点切换未确认时绝不采用下拉框暂选值', async () => {
  const tab = makeTab('甲站', async () => jsonResponse(200, { ok: true }));
  tab.dropdownValue = '乙站'; // 下拉框被点到但尚未保存/获批
  await tab.api.request('/api/business-days');
  assert.equal(tab.requests[0].options.headers.get('X-Station'), encoded('甲站'));
  // 站点未加载（空字符串）时不发送头，交由服务端安全读取当前配置
  tab.station = '';
  await tab.api.request('/api/business-days');
  assert.equal(tab.requests[1].options.headers.has('X-Station'), false);
  // 调用方已显式携带 X-Station 时不被覆盖
  await tab.api.request('/api/business-days', { headers: { 'X-Station': encoded('显式站') } });
  assert.equal(tab.requests[2].options.headers.get('X-Station'), encoded('显式站'));
});

test('409 冲突保留后端错误详情与语义，不压成统一提示', async () => {
  const detail = { code: 'revision_conflict', message: '该记录已被其他会话修改。', current_revision: 7, current_value: { cash: 12 } };
  const tab = makeTab('甲站', async () => jsonResponse(409, { detail }));
  const error = await rejectionOf(tab.api.request('/api/supplements', { method: 'PUT', body: '{}' }));
  assert.ok(error instanceof tab.api.ApiError);
  assert.equal(error.status, 409);
  assert.equal(error.message, '该记录已被其他会话修改。');
  assert.deepEqual(error.detail, detail);
  assert.ok(error instanceof tab.api.ApiError);
  assert.match(String(error), /^ApiError: 该记录已被其他会话修改。/);
});

test('业务错误字符串 detail 原样保留，无 detail 时退回 HTTP 状态', async () => {
  const withDetail = makeTab('甲站', async () => jsonResponse(422, { detail: '班报已确认，不能修改。' }));
  const err1 = await rejectionOf(withDetail.api.request('/api/x'));
  assert.equal(err1.message, '班报已确认，不能修改。');
  assert.equal(err1.status, 422);
  const noDetail = makeTab('甲站', async (url, options) => ({
    ok: false, status: 404, statusText: 'Not Found', headers: new Headers(), json: async () => { throw new Error('no json'); }, text: async () => '',
  }));
  const err2 = await rejectionOf(noDetail.api.request('/api/x'));
  assert.equal(err2.message, '404 Not Found');
  assert.equal(err2.status, 404);
  assert.equal(err2.detail, null);
});

test('调用方可传 fallback，无 detail 时保持页面原有提示文案', async () => {
  const tab = makeTab('甲站', async () => ({
    ok: false, status: 500, statusText: 'Internal Server Error', headers: new Headers(), json: async () => ({}), text: async () => '',
  }));
  const error = await rejectionOf(tab.api.request('/api/x', { fallback: '无法读取该业务日的预览数据。' }));
  assert.equal(error.message, '无法读取该业务日的预览数据。');
});

test('JSON 请求体原样透传，FormData 不手动设置 Content-Type', async () => {
  const tab = makeTab('甲站', async () => jsonResponse(200, { ok: true }));
  await tab.api.request('/api/json', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ a: 1 }) });
  assert.equal(tab.requests[0].options.body, JSON.stringify({ a: 1 }));
  assert.equal(tab.requests[0].options.headers.get('content-type'), 'application/json');
  const form = new FormData();
  form.append('file', 'x');
  await tab.api.request('/api/form', { method: 'POST', body: form });
  assert.equal(tab.requests[1].options.body, form);
  assert.equal(tab.requests[1].options.headers.get('content-type'), null);
  assert.equal(tab.requests[1].options.headers.get('X-Station'), encoded('甲站'));
});

test('无内容响应返回 null，JSON 响应正常解析', async () => {
  const tab = makeTab('甲站', async (url) => (url === '/api/empty'
    ? { ok: true, status: 204, statusText: 'No Content', headers: new Headers(), json: async () => { throw new Error('empty'); }, text: async () => '' }
    : jsonResponse(200, { days: [1, 2] })));
  assert.equal(await tab.api.request('/api/empty'), null);
  assert.deepEqual(await tab.api.request('/api/days'), { days: [1, 2] });
});

test('200 空 JSON 正文返回 null，畸形 JSON 仍抛 SyntaxError', async () => {
  const emptyJson = makeTab('甲站', async () => ({
    ok: true, status: 200, statusText: 'OK',
    headers: new Headers({ 'content-type': 'application/json' }),
    text: async () => '',
  }));
  assert.equal(await emptyJson.api.request('/api/empty-json'), null);
  const blankJson = makeTab('甲站', async () => ({
    ok: true, status: 200, statusText: 'OK',
    headers: new Headers({ 'content-type': 'application/json' }),
    text: async () => '   ',
  }));
  assert.equal(await blankJson.api.request('/api/blank-json'), null);
  const malformed = makeTab('甲站', async () => ({
    ok: true, status: 200, statusText: 'OK',
    headers: new Headers({ 'content-type': 'application/json' }),
    text: async () => '{not-json',
  }));
  const error = await rejectionOf(malformed.api.request('/api/bad-json'));
  assert.ok(error instanceof SyntaxError, '畸形 JSON 必须显式失败而不是吞成 null');
});

test('超时覆盖响应体读取：卡住的 text/blob 同样触发 TimeoutError', async () => {
  // 真实 fetch 中止时 body 读取会以 AbortError 拒绝；桩按此语义模拟。
  const abortableBody = (options) => new Promise((resolve, reject) => {
    const signal = options && options.signal;
    if (signal) {
      signal.addEventListener('abort', () => { const error = new Error('aborted'); error.name = 'AbortError'; reject(error); });
    }
  });
  const neverEndingText = (url, options) => Promise.resolve({
    ok: true, status: 200, statusText: 'OK',
    headers: new Headers({ 'content-type': 'application/json' }),
    text: () => abortableBody(options),
    blob: () => abortableBody(options),
  });
  const tabJson = makeTab('甲站', neverEndingText);
  const jsonError = await rejectionOf(tabJson.api.request('/api/slow-body', { timeout: 20 }));
  assert.equal(jsonError.name, 'TimeoutError');
  assert.ok(tabJson.api.isTimeoutError(jsonError));
  const tabBlob = makeTab('甲站', neverEndingText);
  const blobError = await rejectionOf(tabBlob.api.download('/api/file', { timeout: 20 }));
  assert.equal(blobError.name, 'TimeoutError');
  // 读取正常时超时不误伤：完整响应在时限内返回则成功
  const fast = makeTab('甲站', async () => jsonResponse(200, { ok: 1 }));
  assert.deepEqual(await fast.api.request('/api/fast', { timeout: 5000 }), { ok: 1 });
});

test('RequestInit 标准选项透传，模块自有选项不泄漏给 fetch', async () => {
  const tab = makeTab('甲站', async (url, options) => {
    assert.equal(options.cache, 'no-store');
    assert.equal(options.redirect, 'follow');
    assert.equal(options.mode, 'cors');
    assert.equal(options.referrerPolicy, 'no-referrer');
    assert.equal(options.credentials, 'include');
    assert.equal(options.timeout, undefined);
    assert.equal(options.fallback, undefined);
    assert.equal(options.filename, undefined);
    return jsonResponse(200, { ok: true });
  });
  await tab.api.request('/api/x', {
    method: 'POST', cache: 'no-store', redirect: 'follow', mode: 'cors',
    referrerPolicy: 'no-referrer', credentials: 'include',
    timeout: 5000, fallback: '不应传给 fetch', filename: '不应传给 fetch',
  });
});

test('错误体读取期间的超时不被吞掉，仍上报 TimeoutError', async () => {
  // 409 响应头已到，但错误正文读取卡住：超时触发后必须以 TimeoutError 上抛，
  // 不能被 errorFromResponse 吞成普通 ApiError。
  const slowErrorBody = (url, options) => Promise.resolve({
    ok: false, status: 409, statusText: 'Conflict',
    headers: new Headers({ 'content-type': 'application/json' }),
    json: () => new Promise((resolve, reject) => {
      const signal = options && options.signal;
      if (signal) {
        signal.addEventListener('abort', () => { const error = new Error('aborted'); error.name = 'AbortError'; reject(error); });
      }
    }),
    text: async () => '', blob: async () => ({}),
  });
  const tabTimeout = makeTab('甲站', slowErrorBody);
  const timeoutError = await rejectionOf(tabTimeout.api.request('/api/conflict', { timeout: 20 }));
  assert.equal(timeoutError.name, 'TimeoutError');
  assert.ok(tabTimeout.api.isTimeoutError(timeoutError));
  // 错误体读取期间调用方主动取消：原样 AbortError，不冒充 HTTP 错误
  const tabAbort = makeTab('甲站', slowErrorBody);
  const caller = new AbortController();
  const pending = tabAbort.api.request('/api/conflict', { signal: caller.signal });
  setTimeout(() => caller.abort(), 5);
  const abortError = await rejectionOf(pending);
  assert.equal(abortError.name, 'AbortError');
  assert.ok(tabAbort.api.isAbortError(abortError));
});

test('调用方取消与超时并存时，首个取消原因胜出', async () => {
  // 调用方先取消，但底层请求不随 abort 立即拒绝（晚于 timeout 时限才拒绝）：
  // 必须上报调用方的 AbortError，不得被随后的计时器误判为 TimeoutError。
  const lateReject = (url, options) => new Promise((resolve, reject) => {
    const signal = options && options.signal;
    if (signal) {
      signal.addEventListener('abort', () => {
        setTimeout(() => { const error = new Error('aborted'); error.name = 'AbortError'; reject(error); }, 60);
      });
    }
  });
  const tab = makeTab('甲站', lateReject);
  const caller = new AbortController();
  const pending = tab.api.request('/api/slow', { timeout: 30, signal: caller.signal });
  setTimeout(() => caller.abort(), 5);
  const error = await rejectionOf(pending);
  assert.equal(error.name, 'AbortError');
  assert.ok(!tab.api.isTimeoutError(error));
  // 反向：超时先到，调用方随后再取消，仍上报 TimeoutError
  const tab2 = makeTab('甲站', lateReject);
  const caller2 = new AbortController();
  const pending2 = tab2.api.request('/api/slow', { timeout: 20, signal: caller2.signal });
  setTimeout(() => caller2.abort(), 40);
  const error2 = await rejectionOf(pending2);
  assert.equal(error2.name, 'TimeoutError');
  assert.ok(tab2.api.isTimeoutError(error2));
});

test('超时与主动取消可区分，且互不破坏调用方 signal 透传', async () => {
  const hanging = (url, options) => new Promise((resolve, reject) => {
    const signal = options && options.signal;
    if (signal) signal.addEventListener('abort', () => { const error = new Error('aborted'); error.name = 'AbortError'; reject(error); });
  });
  // 超时 → TimeoutError，不是 AbortError
  const tabTimeout = makeTab('甲站', hanging);
  const timeoutError = await rejectionOf(tabTimeout.api.request('/api/slow', { timeout: 20 }));
  assert.equal(timeoutError.name, 'TimeoutError');
  assert.ok(tabTimeout.api.isTimeoutError(timeoutError));
  assert.ok(!tabTimeout.api.isAbortError(timeoutError));
  // 调用方主动取消 → 原样 AbortError
  const tabAbort = makeTab('甲站', hanging);
  const caller = new AbortController();
  const pending = tabAbort.api.request('/api/slow', { signal: caller.signal });
  setTimeout(() => caller.abort(), 5);
  const abortError = await rejectionOf(pending);
  assert.equal(abortError.name, 'AbortError');
  assert.ok(tabAbort.api.isAbortError(abortError));
  assert.ok(!tabAbort.api.isTimeoutError(abortError));
  // 无超时时调用方 signal 原样传给 fetch（不破坏既有竞态控制）
  const tabPassthrough = makeTab('甲站', async (url, options) => {
    assert.equal(options.signal, caller2.signal);
    return jsonResponse(200, {});
  });
  const caller2 = new AbortController();
  await tabPassthrough.api.request('/api/x', { signal: caller2.signal, timeout: 0 });
});

test('keepalive 等 fetch 选项原样透传', async () => {
  const tab = makeTab('甲站', async () => jsonResponse(200, { cancelled: true }));
  await tab.api.request('/api/smart-import/previews/p1', { method: 'DELETE', keepalive: true });
  assert.equal(tab.requests[0].options.method, 'DELETE');
  assert.equal(tab.requests[0].options.keepalive, true);
});

test('下载携带站点头，处理文件名、Blob 清理与失败响应', async () => {
  const ok = makeTab('甲站', async () => ({
    ok: true, status: 200, statusText: 'OK',
    headers: new Headers({
      'content-type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      'content-disposition': 'attachment; filename="report.xlsx"',
    }),
    blob: async () => ({ size: 3 }),
    json: async () => { throw new Error('not json'); }, text: async () => '',
  }));
  const result = await ok.api.download('/api/reports/download/x/report.xlsx');
  assert.equal(result.filename, 'report.xlsx');
  assert.equal(result.objectUrl, 'blob:fake/1');
  assert.equal(ok.requests[0].options.headers.get('X-Station'), encoded('甲站'));
  assert.equal(ok.clicked.length, 1);
  assert.equal(ok.clicked[0].download, 'report.xlsx');
  assert.equal(ok.clicked[0].rel, 'noopener');
  assert.equal(ok.revokedUrls.length, 0, 'revoke 应在点击后的下一个宏任务执行');
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(ok.revokedUrls, ['blob:fake/1'], 'Blob URL 必须被清理');
  // 显式文件名优先于 Content-Disposition
  await ok.api.download('/api/reports/download/x/report.xlsx', { filename: '别名.xlsx' });
  assert.equal(ok.clicked[1].download, '别名.xlsx');
  // 失败响应：保留后端 detail，不再是无差别的“下载失败（409）”
  const detail = { message: '请求站点与批次站点不一致。' };
  const fail = makeTab('甲站', async () => jsonResponse(409, { detail }));
  const error = await rejectionOf(fail.api.download('/api/reports/download/x/report.xlsx'));
  assert.equal(error.name, 'ApiError');
  assert.equal(error.status, 409);
  assert.equal(error.message, '请求站点与批次站点不一致。');
  assert.deepEqual(error.detail, detail);
  assert.equal(fail.createdUrls.length, 0, '失败响应不得创建 Blob URL');
});

test('下载可固定发起站点，作用域失效时不创建或点击文件链接', async () => {
  const tab = makeTab('乙站', async () => ({
    ok: true, status: 200, statusText: 'OK',
    headers: new Headers({ 'content-type': 'application/octet-stream' }),
    blob: async () => ({ size: 4 }),
    json: async () => { throw new Error('binary'); }, text: async () => '',
  }));
  const result = await tab.api.download('/api/reports/download/old/report.xlsx', {
    stationName: '甲站',
    shouldDownload: () => false,
  });
  assert.equal(tab.requests[0].options.headers.get('X-Station'), encoded('甲站'));
  assert.equal(result.cancelled, true);
  assert.equal(tab.createdUrls.length, 0);
  assert.equal(tab.clicked.length, 0);
});

test('保存响应丢失时重试同一编号，失败后的手动重试继续沿用回执', async () => {
  let failed=true;
  const tab=makeTab('A',()=>failed ? new TypeError('connection lost') : jsonResponse(200,{revision:2}));
  const options={method:'PUT',body:JSON.stringify({expected_revision:1,data:{}})};
  await assert.rejects(tab.api.request('/api/shifts/2026-09-30/draft',options),/connection lost/);
  assert.equal(tab.requests.length,2);
  failed=false;
  await tab.api.request('/api/shifts/2026-09-30/draft',options);
  const keys=tab.requests.map(r=>r.options.headers.get('X-Save-Request'));
  assert(keys[0]);assert.equal(new Set(keys).size,1);
});

test('保存修订冲突不自动重试，也不吞掉冲突详情', async () => {
  const tab=makeTab('A',()=>jsonResponse(409,{detail:'来源已改变'}));
  await assert.rejects(tab.api.request('/api/business-days/2026-09-30/daily-returns',{method:'PUT',body:'{}'}),/来源已改变/);
  assert.equal(tab.requests.length,1);
});

test('历史日期提交一次，未来日期写入直接返回结构化错误', async () => {
  const day = '2026-06-25';
  const future = '2099-01-01';
  const detail = {code:'business_date_read_only',locked_dates:[future],
    read_only_reasons:{[future]:'future_business_date'}};
  const tab = makeTab('甲', (url) => String(url).includes(future)
    ? jsonResponse(409,{detail}) : jsonResponse(200,{saved:true}));
  const options = {method:'PUT',body:'{"expected_revision":3}'};
  assert.equal((await tab.api.request('/api/business-days/' + day + '/daily-prices',options)).saved,true);
  await assert.rejects(tab.api.request('/api/business-days/' + future + '/daily-prices',options),
    error => error.detail.code === 'business_date_read_only');
  assert.equal(tab.requests.length,2);
});

test('确认导入响应丢失后用原站点和原批次重试', async () => {
  let first = true;
  const tab = makeTab('甲站', () => {
    if (first) {
      first = false;
      return new TypeError('connection lost');
    }
    return jsonResponse(200, {imported_count: 1});
  });
  const body = JSON.stringify({preview_id: 'original', selections: [{file_id:'order', selected:true}]});
  const result = await tab.api.request('/api/smart-import/commit', {method:'POST', stationName:'甲站', body});
  assert.equal(result.imported_count, 1);
  assert.equal(tab.requests.length, 2);
  for (const attempt of tab.requests) {
    assert.equal(attempt.options.body, body);
    assert.equal(attempt.options.headers.get('X-Station'), encoded('甲站'));
  }
});
