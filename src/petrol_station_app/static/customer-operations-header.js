var PetrolCustomerOperationsHeaderBundle = (() => {
  // frontend/customer-operations-header.js
  var { createApp } = window.PetrolVue || {};
  var CustomerOperationsHeader = {
    template: `<header class="customer-analysis-header"><div><h1>\u5BA2\u6237\u8FD0\u8425</h1><p>\u8BC6\u522B\u91CD\u70B9\u5BA2\u6237\uFF0C\u5B89\u6392\u8DDF\u8FDB\u5E76\u67E5\u770B\u6D88\u8D39\u4F9D\u636E</p></div><div class="customer-header-tools"><button id="customer-phone-lookup-open" class="secondary-button" type="button">\u624B\u673A\u53F7\u67E5\u8BE2</button><button id="customer-platform-entry" class="customer-platform-entry" type="button">\u7591\u4F3C\u5E73\u53F0\u8D26\u6237 <strong>0</strong></button></div></header>`
  };
  function mountCustomerOperationsHeader() {
    const mount = document.getElementById("customer-operations-header-app");
    if (!mount || mount.dataset.vueMounted || !createApp) return;
    createApp(CustomerOperationsHeader).mount(mount);
    mount.dataset.vueMounted = "true";
  }
  window.PetrolCustomerOperationsHeader = { mount: mountCustomerOperationsHeader };
  mountCustomerOperationsHeader();
})();
