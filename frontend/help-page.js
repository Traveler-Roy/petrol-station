import { state as nav } from './global-navigation.js';

const workflowSteps = [
  { title: "上传订单", description: "选择当天导出的订单明细，系统根据表内支付时间识别日期。" },
  { title: "上传班报", description: "单独选择综合班报，系统会先核对它与订单是否属于同一业务日。" },
  { title: "订单价档", description: "按每笔订单实付金额÷升数得到成交价，四舍五入到两位后汇总；可在报表内核对、修改和合并。" },
  { title: "回罐核对", description: "按油品确认回罐升数，无回罐明确填0；回罐归入原价档，只增加走字，不增加销量或收款。班报差额仅供核对。" },
  { title: "表内补录与核对", description: "打开报表预览，补录并核对数据；保存修改在顶部操作栏。两张表的价档分别修改、分别保存。" },
  { title: "确认班报", description: "确认业务日、订单口径和班报口径无误。" },
  { title: "生成报表", description: "核对后点击生成报表，下载对应文件。" },
];

const helpSections = [
  { title: "按来源订单合并", parts: [{ text: "在快报明细或油交接班价档中勾选某油品一行，点击底部“查看来源并合并”。按支付方式、优惠类型筛选，勾选订单并填写采用单价。移入升数决定取走多少，采用升数用于人工修正；剩余销量留在原价档。确认合并后再保存。" }] },
  { title: "保存、撤销与恢复", parts: [{ text: "保存修改不会清空本次打开期间的撤销和恢复记录。保存后仍可撤销，再次保存即可；两张报表互不覆盖。换站点、换业务日或重新打开程序会重新建立操作历史。" }] },
  {
    title: "业务日怎么计算",
    parts: [
      { text: "默认业务日范围是当天 08:00（含）到次日 08:00（不含），也就是 " },
      { code: "[08:00, 次日 08:00)" },
      { text: "。文件名和下载时间不参与判断；管理员可以在系统设置中调整开始时间。" },
    ],
  },
  { title: "传错文件怎么办", parts: [{ text: "进入“历史业务日”，打开对应日期的“数据来源”，删除错误文件后重新上传；随后重新核对并生成报表。" }] },
  { title: "本地数据与退出程序", parts: [{ text: "数据库、原始文件、报表和备份只保存在本机。可在系统设置中点击“打开数据目录”。完全退出时请关闭程序窗口；如果端口仍被占用，请先保存修改，核对任务管理器中对应程序的路径后再结束该实例，避免误关其他正在运行的站点。" }] },
];

export const HelpPage = {
  data() {
    return { workflowSteps, helpSections, nav };
  },
  template: `
    <div class="help-page-content">
      <header class="view-header"><h2>帮助与使用说明</h2><p>了解每日流程、报表合并和常见问题处理方法。</p></header>
      <section class="help-section" aria-label="版本信息">
        <h3>版本信息</h3>
        <p>软件版本：<strong id="help-app-version">{{ nav.appVersion || (nav.versionLoaded ? '未提供版本号' : '读取中…') }}</strong></p>
        <p v-if="nav.appVersion.includes('-')">测试版本，尚待验收。</p>
        <p>构建编号：<code id="help-build-id">{{ nav.buildId || '未提供构建编号' }}</code></p>
      </section>
      <section class="help-workflow" aria-labelledby="help-daily-title">
        <h3 id="help-daily-title">每日工作流程（七步）</h3>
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
