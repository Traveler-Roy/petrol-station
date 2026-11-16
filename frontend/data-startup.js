import { PetrolStationAPI as api } from './api.js';

// Runs before mounting the business UI. Use textContent for paths and errors;
// no customer data or database content enters this page.
export async function prepareDataStartup() {
  let state;
  try { state = await api.request('/api/startup'); }
  catch (error) { state = {state:'error', message:error.message}; }
  if (state.state === 'ready') return;
  const panel = document.createElement('section');
  panel.className = 'data-startup';
  panel.innerHTML = `<div class="data-startup-card"><h1></h1><p class="data-startup-description"></p>
    <p class="data-startup-location"></p><p role="alert"></p>
    <label><input type="checkbox"> 我已关闭其他版本程序，并确认执行以下操作</label>
    <div><button type="button" class="data-startup-action"></button> <button type="button" class="data-startup-retry">重新检查</button></div>
    <p class="data-startup-note">首次建立新环境后，请录入必要的前日销量、累计基数和交班读数。经营分析仅覆盖新环境内已有的资料，缺失日期不算作零。</p></div>`;
  document.body.append(panel);
  const title = panel.querySelector('h1');
  const description = panel.querySelector('.data-startup-description');
  const location = panel.querySelector('.data-startup-location');
  const errorBox = panel.querySelector('[role="alert"]');
  const check = panel.querySelector('input');
  const action = panel.querySelector('.data-startup-action');
  const retry = panel.querySelector('.data-startup-retry');
  let busy = false;
  function render() {
    const legacy = state.state === 'legacy', upgrade = state.state === 'upgrade';
    title.textContent = legacy ? '建立新的测试环境' : upgrade ? '本次更新需要升级数据' : '数据暂时无法打开';
    description.textContent = legacy
      ? '先备份并校验旧测试资料，再建立独立的新数据目录。旧目录保留，旧业务数据不会导入新环境。'
      : upgrade ? '先保存完整备份，在副本中升级并校验。全部成功后才启用升级结果；日常版本更新无需重新建库。'
      : state.state === 'newer' ? '数据库来自更新版本，请用对应的新版本打开。当前程序不会降级或清空数据。'
      : state.message || '数据身份无法识别。请保留原目录，联系维护人员检查。';
    location.textContent = state.data_directory ? `当前数据目录：${state.data_directory}` : '';
    check.parentElement.hidden = !(legacy || upgrade);
    action.hidden = !(legacy || upgrade);
    action.textContent = busy ? '正在处理，请等待…' : legacy ? '封存旧数据并建立新环境' : '备份并升级数据';
    action.disabled = busy || !check.checked;
    check.disabled = retry.disabled = busy;
  }
  render();
  return new Promise(resolve => {
    check.onchange = render;
    async function run(mutation) {
      if (busy) return;
      busy = true; errorBox.textContent = ''; render();
      try {
        state = await api.request('/api/startup', mutation ? {
          method:'POST', timeout:0, headers:{'Content-Type':'application/json'},
          body:JSON.stringify({action:state.state === 'legacy' ? 'new-test' : 'upgrade', expected_token:state.token, confirmed:check.checked})
        } : {});
        if (state.state === 'ready') { panel.remove(); resolve(); return; }
      } catch (error) { errorBox.textContent = error.message; }
      finally { busy = false; render(); }
    }
    action.onclick = () => run(true);
    retry.onclick = () => run(false);
  });
}
