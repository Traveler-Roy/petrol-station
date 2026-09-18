var PetrolHelpPageBundle = (() => {
  var __defProp = Object.defineProperty;
  var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
  var __getOwnPropNames = Object.getOwnPropertyNames;
  var __hasOwnProp = Object.prototype.hasOwnProperty;
  var __export = (target, all) => {
    for (var name in all)
      __defProp(target, name, { get: all[name], enumerable: true });
  };
  var __copyProps = (to, from, except, desc) => {
    if (from && typeof from === "object" || typeof from === "function") {
      for (let key of __getOwnPropNames(from))
        if (!__hasOwnProp.call(to, key) && key !== except)
          __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
    }
    return to;
  };
  var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);

  // frontend/help-page.js
  var help_page_exports = {};
  __export(help_page_exports, {
    mountHelpPage: () => mountHelpPage
  });
  var { createApp } = window.PetrolVue || {};
  var workflowSteps = [
    { title: "\u4E0A\u4F20\u8BA2\u5355", description: "\u9009\u62E9\u5F53\u5929\u5BFC\u51FA\u7684\u8BA2\u5355\u660E\u7EC6\uFF0C\u7CFB\u7EDF\u6839\u636E\u8868\u5185\u652F\u4ED8\u65F6\u95F4\u8BC6\u522B\u65E5\u671F\u3002" },
    { title: "\u4E0A\u4F20\u73ED\u62A5", description: "\u5355\u72EC\u9009\u62E9\u7EFC\u5408\u73ED\u62A5\uFF0C\u7CFB\u7EDF\u4F1A\u5148\u6838\u5BF9\u5B83\u4E0E\u8BA2\u5355\u662F\u5426\u5C5E\u4E8E\u540C\u4E00\u4E1A\u52A1\u65E5\u3002" },
    { title: "\u6838\u5BF9\u5DEE\u5F02", description: "\u5148\u770B\u7ED3\u8BBA\uFF1B\u53EA\u6709\u53D1\u73B0\u5DEE\u5F02\u65F6\u624D\u9700\u8981\u5C55\u5F00\u9010\u67AA\u548C\u8865\u5145\u6570\u636E\u3002" },
    { title: "\u786E\u8BA4\u7ED3\u679C", description: "\u786E\u8BA4\u4E1A\u52A1\u65E5\u3001\u8BA2\u5355\u53E3\u5F84\u548C\u73ED\u62A5\u53E3\u5F84\u65E0\u8BEF\u3002" },
    { title: "\u751F\u6210\u62A5\u8868", description: "\u5B8C\u6210\u540E\u81EA\u52A8\u8FDB\u5165\u7ECF\u8425\u770B\u677F\uFF0C\u53EF\u4E0B\u8F7D\u5168\u90E8\u62A5\u8868\u3002" }
  ];
  var helpSections = [
    {
      title: "\u4E1A\u52A1\u65E5\u600E\u4E48\u8BA1\u7B97",
      parts: [
        { text: "\u9ED8\u8BA4\u4E1A\u52A1\u65E5\u8303\u56F4\u662F\u5F53\u5929 08:00\uFF08\u542B\uFF09\u5230\u6B21\u65E5 08:00\uFF08\u4E0D\u542B\uFF09\uFF0C\u4E5F\u5C31\u662F " },
        { code: "[08:00, \u6B21\u65E5 08:00)" },
        { text: "\u3002\u6587\u4EF6\u540D\u548C\u4E0B\u8F7D\u65F6\u95F4\u4E0D\u53C2\u4E0E\u5224\u65AD\uFF1B\u7BA1\u7406\u5458\u53EF\u4EE5\u5728\u7CFB\u7EDF\u8BBE\u7F6E\u4E2D\u8C03\u6574\u5F00\u59CB\u65F6\u95F4\u3002" }
      ]
    },
    { title: "\u4F20\u9519\u6587\u4EF6\u600E\u4E48\u529E", parts: [{ text: "\u8FDB\u5165\u201C\u5386\u53F2\u4E1A\u52A1\u65E5\u201D\uFF0C\u6253\u5F00\u5BF9\u5E94\u65E5\u671F\u7684\u201C\u6570\u636E\u6765\u6E90\u201D\uFF0C\u5220\u9664\u9519\u8BEF\u6587\u4EF6\u540E\u91CD\u65B0\u4E0A\u4F20\uFF1B\u968F\u540E\u91CD\u65B0\u6838\u5BF9\u5E76\u751F\u6210\u62A5\u8868\u3002" }] },
    { title: "\u672C\u5730\u6570\u636E\u4E0E\u9000\u51FA\u7A0B\u5E8F", parts: [{ text: "\u6570\u636E\u5E93\u3001\u539F\u59CB\u6587\u4EF6\u3001\u62A5\u8868\u548C\u5907\u4EFD\u53EA\u4FDD\u5B58\u5728\u672C\u673A\u3002\u53EF\u5728\u7CFB\u7EDF\u8BBE\u7F6E\u4E2D\u70B9\u51FB\u201C\u6253\u5F00\u6570\u636E\u76EE\u5F55\u201D\u3002\u5B8C\u5168\u9000\u51FA\u65F6\u8BF7\u5173\u95ED\u7A0B\u5E8F\u7A97\u53E3\uFF1B\u5982\u679C\u7AEF\u53E3\u4ECD\u88AB\u5360\u7528\uFF0C\u53EF\u5728\u4EFB\u52A1\u7BA1\u7406\u5668\u4E2D\u7ED3\u675F\u4E24\u4E2A\u540C\u540D EXE \u8FDB\u7A0B\u3002" }] },
    { title: "Windows 7 \u4F7F\u7528\u524D\u51C6\u5907", parts: [{ text: "\u9700\u8981 Windows 7 SP1\uFF0C\u5E76\u5B89\u88C5\u7CFB\u7EDF\u66F4\u65B0 KB3063858\u3002\u63A8\u8350\u4F7F\u7528 Firefox 115 ESR\u3002" }] }
  ];
  var HelpPage = {
    data() {
      return { workflowSteps, helpSections };
    },
    template: `
    <div class="help-page-content">
      <header class="view-header"><h2>\u5E2E\u52A9\u4E0E\u4F7F\u7528\u8BF4\u660E</h2><p>\u4E86\u89E3\u6BCF\u65E5\u4E94\u6B65\u5DE5\u4F5C\u3001\u4E1A\u52A1\u65E5\u5F52\u5C5E\u548C\u5E38\u89C1\u95EE\u9898\u5904\u7406\u65B9\u6CD5\u3002</p></header>
      <section class="help-workflow" aria-labelledby="help-daily-title">
        <h3 id="help-daily-title">\u6BCF\u5929\u6309\u8FD9\u4E94\u6B65\u5B8C\u6210\u5DE5\u4F5C</h3>
        <ol>
          <li v-for="step in workflowSteps" :key="step.title"><strong>{{ step.title }}</strong><span>{{ step.description }}</span></li>
        </ol>
      </section>
      <section v-for="section in helpSections" :key="section.title" class="help-section">
        <h3>{{ section.title }}</h3>
        <p><template v-for="(part, index) in section.parts" :key="index"><code v-if="part.code">{{ part.code }}</code><template v-else>{{ part.text }}</template></template></p>
      </section>
    </div>
  `
  };
  function mountHelpPage() {
    const mount = document.getElementById("help-app");
    if (!mount || mount.dataset.vueMounted === "true" || !createApp) return;
    createApp(HelpPage).mount(mount);
    mount.dataset.vueMounted = "true";
  }
  window.PetrolHelpPage = { mount: mountHelpPage };
  mountHelpPage();
  return __toCommonJS(help_page_exports);
})();
