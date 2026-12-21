/**
 * Mindpool strings, merged into the dashboard's i18next "translation"
 * bundle under the `mindpool` key.
 *
 * Upstream loads each locale lazily and skips loading when a bundle already
 * exists, so these strings are added only after upstream adds its own bundle.
 */
import i18n from "i18next";

const zh = {
  nav: { home: "任务工作台" },
  home: {
    title: "今天想交给我什么任务？",
    subtitle: "说清楚要什么结果，我来做，做完把交付物放在右边。",
    placeholder:
      "例如：把这周的会议纪要整理成一页周报，列出决定事项和待办，输出 Word 文档",
    expert: "交给",
    noExpert: "还没有可用的专家，先到「专家」页面启动一个。",
    submit: "交给 AI",
    submitting: "正在提交…",
    submitted: "任务已交出，正在进行中",
    submitFailed: "任务没有交出去：{{reason}}",
    templates: "常用任务",
    board: "我的任务",
    refresh: "刷新",
    empty: "还没有任务。写下第一个任务试试。",
    loadFailed: "任务列表读取失败：{{reason}}",
    columns: {
      running: "进行中",
      waiting: "等你确认",
      done: "已完成",
    },
    open: "查看过程",
    deliverables: "交付物",
    noDeliverables: "任务产出的文件会出现在这里。",
    download: "下载",
    downloadFailed: "下载失败：{{reason}}",
    fromTask: "来自：{{title}}",
    untitled: "未命名任务",
    filesCount: "{{count}} 个文件",
    justNow: "刚刚",
  },
  templates: {
    weekly: {
      label: "写周报",
      prompt:
        "根据我接下来提供的本周工作要点，写一份一页的周报：本周完成、问题与风险、下周计划。输出为 Word 文档。\n\n本周工作要点：",
    },
    minutes: {
      label: "整理会议纪要",
      prompt:
        "把下面的会议记录整理成会议纪要：会议主题、参会人、讨论要点、决定事项、待办（负责人和截止日期）。输出为 Word 文档。\n\n会议记录：",
    },
    research: {
      label: "行业调研",
      prompt:
        "就以下主题做一次调研，给出市场概况、主要玩家、趋势和机会，引用来源链接，输出一份 Markdown 报告：\n\n主题：",
    },
    data: {
      label: "分析表格数据",
      prompt:
        "分析我上传的表格数据，找出关键指标的变化和异常，给出结论和建议，并生成一份带图表的 Excel 或 PPT。",
    },
    email: {
      label: "起草邮件",
      prompt: "帮我起草一封邮件，语气专业简洁。\n\n收件人和目的：",
    },
  },
};

const en: typeof zh = {
  nav: { home: "Task workbench" },
  home: {
    title: "What should I take off your plate today?",
    subtitle:
      "Describe the result you want. I do the work and put the deliverables on the right.",
    placeholder:
      "e.g. Turn this week's meeting notes into a one-page weekly report with decisions and to-dos, as a Word file",
    expert: "Assign to",
    noExpert: "No expert is running yet. Start one on the Experts page.",
    submit: "Assign",
    submitting: "Submitting…",
    submitted: "Task assigned and running",
    submitFailed: "The task was not assigned: {{reason}}",
    templates: "Common tasks",
    board: "My tasks",
    refresh: "Refresh",
    empty: "No tasks yet. Write your first one above.",
    loadFailed: "Could not load tasks: {{reason}}",
    columns: { running: "Running", waiting: "Needs you", done: "Done" },
    open: "Open",
    deliverables: "Deliverables",
    noDeliverables: "Files your tasks produce show up here.",
    download: "Download",
    downloadFailed: "Download failed: {{reason}}",
    fromTask: "From: {{title}}",
    untitled: "Untitled task",
    filesCount: "{{count}} files",
    justNow: "just now",
  },
  templates: {
    weekly: {
      label: "Weekly report",
      prompt:
        "Write a one-page weekly report from the notes I give below: done this week, issues and risks, next week. Output a Word file.\n\nNotes:",
    },
    minutes: {
      label: "Meeting minutes",
      prompt:
        "Turn the notes below into meeting minutes: topic, attendees, discussion, decisions, to-dos with owner and due date. Output a Word file.\n\nNotes:",
    },
    research: {
      label: "Market research",
      prompt:
        "Research the topic below: market overview, key players, trends and opportunities, with source links. Output a Markdown report.\n\nTopic:",
    },
    data: {
      label: "Analyze a spreadsheet",
      prompt:
        "Analyze the spreadsheet I upload, find changes and outliers in the key metrics, give conclusions and suggestions, and produce an Excel or PPT with charts.",
    },
    email: {
      label: "Draft an email",
      prompt: "Draft a concise, professional email.\n\nRecipient and purpose:",
    },
  },
};

const BUNDLES: Record<string, typeof zh> = { zh, en };

function mergeInto(lng: string): void {
  const locale = lng.toLowerCase().startsWith("zh") ? "zh" : "en";
  if (lng !== locale) return;
  if (!i18n.hasResourceBundle(locale, "translation")) return;
  if (i18n.exists("mindpool.nav.home", { lng: locale })) return;
  i18n.addResourceBundle(
    locale,
    "translation",
    { mindpool: BUNDLES[locale] },
    true,
    true,
  );
}

let installed = false;

function attachToStore(): void {
  i18n.store.on("added", (lng: string) => mergeInto(lng));
  for (const lng of Object.keys(BUNDLES)) mergeInto(lng);
}

export function installMindpoolStrings(): void {
  if (installed) return;
  installed = true;
  if (i18n.store) attachToStore();
  else i18n.on("initialized", attachToStore);
}

installMindpoolStrings();
