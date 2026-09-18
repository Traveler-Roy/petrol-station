const { createApp } = window.PetrolVue || {};

const CustomerOperationsHeader = {
  template: `<header class="customer-analysis-header"><div><h1>客户运营</h1><p>识别重点客户，安排跟进并查看消费依据</p></div><div class="customer-header-tools"><button id="customer-phone-lookup-open" class="secondary-button" type="button">手机号查询</button><button id="customer-platform-entry" class="customer-platform-entry" type="button">疑似平台账户 <strong>0</strong></button></div></header>`,
};
function mountCustomerOperationsHeader() {
  const mount = document.getElementById("customer-operations-header-app");
  if (!mount || mount.dataset.vueMounted || !createApp) return;
  createApp(CustomerOperationsHeader).mount(mount);
  mount.dataset.vueMounted = "true";
}
window.PetrolCustomerOperationsHeader = { mount: mountCustomerOperationsHeader };
mountCustomerOperationsHeader();
