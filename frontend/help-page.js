const { createApp } = window.PetrolVue || {};

const workflowSteps = [
  { title: "上传订单", description: "选择当天导出的订单明细，系统根据表内支付时间识别日期。" },
  { title: "上传班报", description: "单独选择综合班报，系统会先核对它与订单是否属于同一业务日。" },
  { title: "核对差异", description: "先看结论；只有发现差异时才需要展开逐枪和补充数据。" },
  { title: "确认结果", description: "确认业务日、订单口径和班报口径无误。" },
  { title: "生成报表", description: "完成后自动进入经营看板，可下载全部报表。" },
];

const helpSections = [
  {
    title: "业务日怎么计算",
    parts: [
      { text: "默认业务日范围是当天 08:00（含）到次日 08:00（不含），也就是 " },
      { code: "[08:00, 次日 08:00)" },
      { text: "。文件名和下载时间不参与判断；管理员可以在系统设置中调整开始时间。" },
    ],
  },
  { title: "传错文件怎么办", parts: [{ text: "进入“历史业务日”，打开对应日期的“数据来源”，删除错误文件后重新上传；随后重新核对并生成报表。" }] },
  { title: "本地数据与退出程序", parts: [{ text: "数据库、原始文件、报表和备份只保存在本机。可在系统设置中点击“打开数据目录”。完全退出时请关闭程序窗口；如果端口仍被占用，可在任务管理器中结束两个同名 EXE 进程。" }] },
  { title: "Windows 7 使用前准备", parts: [{ text: "需要 Windows 7 SP1，并安装系统更新 KB3063858。推荐使用 Firefox 115 ESR。" }] },
];

const HelpPage = {
  data() {
    return { workflowSteps, helpSections };
  },
  template: `
    <div class="help-page-content">
      <header class="view-header"><h2>帮助与使用说明</h2><p>了解每日五步工作、业务日归属和常见问题处理方法。</p></header>
      <section class="help-workflow" aria-labelledby="help-daily-title">
        <h3 id="help-daily-title">每天按这五步完成工作</h3>
        <ol>
          <li v-for="step in workflowSteps" :key="step.title"><strong>{{ step.title }}</strong><span>{{ step.description }}</span></li>
        </ol>
      </section>
      <section v-for="section in helpSections" :key="section.title" class="help-section">
        <h3>{{ section.title }}</h3>
        <p><template v-for="(part, index) in section.parts" :key="index"><code v-if="part.code">{{ part.code }}</code><template v-else>{{ part.text }}</template></template></p>
      </section>
    </div>
  `,
};

export function mountHelpPage() {
  const mount = document.getElementById("help-app");
  if (!mount || mount.dataset.vueMounted === "true" || !createApp) return;
  createApp(HelpPage).mount(mount);
  mount.dataset.vueMounted = "true";
}

window.PetrolHelpPage = { mount: mountHelpPage };
mountHelpPage();
