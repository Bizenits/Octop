/** Company server admin: enrolled computers, work policy, gateway usage, sessions. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  Alert,
  App,
  Button,
  Form,
  InputNumber,
  Input,
  Popconfirm,
  Select,
  Switch,
  Table,
  Tabs,
  Tag,
} from "antd";
import dayjs from "dayjs";
import PageShell from "@/layouts/PageShell";
import AccessTab from "../Compliance/AccessTab";
import OverviewTab from "../Ops/OverviewTab";
import JobsTab from "../Collab/JobsTab";
import DocSourcesTab from "../Collab/DocSourcesTab";
import ArchivesAuditTab from "../Collab/ArchivesAuditTab";
import FeedbackTab from "../Ops/FeedbackTab";
import SubmissionsTab from "../Ops/SubmissionsTab";
import HealthTab from "../Org/HealthTab";
import StorageTab from "../Reliability/StorageTab";
import { FallbackFields, fallbacksFromForm, fallbacksToForm } from "../Reliability/FallbackFields";
import OrgTab from "../Org/OrgTab";
import AuditTab from "../Compliance/AuditTab";
import DlpEventsPanel from "../Compliance/DlpEventsPanel";
import DlpRulesPanel from "../Compliance/DlpRulesPanel";
import SpotChecksTab from "../Compliance/SpotChecksTab";
import { complianceApi, type Duty, type MyAccess } from "../Compliance/api";
import RecordsView from "../WorkRecords/RecordsView";
import ReleasesTab from "../Releases/ReleasesTab";
import InsightsTab from "../Insights/InsightsTab";
import CatalogTab from "../Catalog/CatalogTab";
import PersonalPolicyTab from "../PersonalMode/PersonalPolicyTab";
import DepartmentsTab from "../Departments/DepartmentsTab";
import AlertsTab from "../Departments/AlertsTab";
import PrivacyTab from "../Departments/PrivacyTab";
import TwinsTab from "../Twin/TwinsTab";
import { WorkRulesFields, workRulesFromForm, workRulesToForm } from "../Departments/WorkRules";
import {
  serverApi,
  type Device,
  type PolicyView,
  type SessionRow,
  type UsageRow,
  type WorkPolicy,
} from "../mindpool/api";
import "../i18n";

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

const ts = (v: number) => (v ? dayjs.unix(v).format("YYYY-MM-DD HH:mm") : "—");

function modelKey(m: { provider: string; model: string }): string {
  return `${m.provider}\u0000${m.model}`;
}

export default function AdminPage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [devices, setDevices] = useState<Device[]>([]);
  const [policy, setPolicy] = useState<PolicyView | null>(null);
  const [usage, setUsage] = useState<UsageRow[]>([]);
  const [days, setDays] = useState(7);
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [access, setAccess] = useState<MyAccess | null>(null);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();

  const load = useCallback(async () => {
    try {
      const mine = await complianceApi.me();
      setAccess(mine);
      if (mine.needs_mfa || !mine.duties.length) return;
      const may = (...duties: Duty[]) => duties.some((d) => mine.duties.includes(d));
      const [d, u, s, p] = await Promise.all([
        serverApi.devices(),
        serverApi.usage(days),
        may("system", "audit") ? serverApi.sessions() : [],
        may("system") ? serverApi.policy() : null,
      ]);
      setDevices(d);
      setUsage(u.rows);
      setSessions(s);
      setPolicy(p);
      if (!p) return;
      form.setFieldsValue({
        ...p.policy,
        models: p.policy.models.map(modelKey),
        fallbacks: fallbacksToForm(p.policy.models),
        calls_per_minute: p.policy.calls_per_minute ?? 0,
        approval_tools: p.policy.approval_tools.join(", "),
        redact_patterns: (p.policy.redact_patterns ?? []).join("\n"),
        ask_again: false,
        ...workRulesToForm(p.policy),
      });
    } catch (err) {
      message.error(errorText(err));
    }
  }, [days, form, message]);

  useEffect(() => {
    void load();
  }, [load]);

  const revoke = async (id: string) => {
    try {
      await serverApi.revoke(id);
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const save = async () => {
    if (!policy) return;
    const v = await form.validateFields();
    const byKey = new Map(policy.available_models.map((m) => [modelKey(m), m]));
    const models = (v.models as string[])
      .map((k) => byKey.get(k))
      .filter((m): m is NonNullable<typeof m> => !!m)
      .map((m) => ({
        id: m.model,
        provider: m.provider,
        model: m.model,
        name: m.name ?? null,
        fallbacks: fallbacksFromForm(modelKey(m), v.fallbacks, policy.available_models),
      }));
    const body: WorkPolicy = {
      models,
      default_model: v.default_model ?? "",
      daily_token_quota: v.daily_token_quota ?? 0,
      calls_per_minute: v.calls_per_minute ?? 0,
      watermark: v.watermark ?? true,
      banner: v.banner ?? true,
      banner_text: v.banner_text ?? "",
      live_view: v.live_view ?? true,
      record_level: v.record_level,
      retention_days: v.retention_days ?? 365,
      redact_patterns: String(v.redact_patterns ?? "")
        .split("\n")
        .map((x) => x.trim())
        .filter(Boolean),
      notice_text: v.notice_text ?? "",
      // "Ask again" makes everyone confirm again; the server also does this when
      // the notice text or the record level changes.
      notice_version: (policy.policy.notice_version ?? 1) + (v.ask_again ? 1 : 0),
      refresh_seconds: v.refresh_seconds ?? 300,
      min_client_version: v.min_client_version ?? "0.1.0",
      lock_model_settings: !!v.lock_model_settings,
      approval_tools: String(v.approval_tools ?? "")
        .split(/[,，\s]+/)
        .map((x) => x.trim())
        .filter(Boolean),
      ...workRulesFromForm(v),
    };
    setSaving(true);
    try {
      const res = await serverApi.savePolicy(body);
      message.success(t("mindpool.admin.saved", { version: res.version }));
      await load();
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const devicesTab = (
    <Table<Device>
      rowKey="device_id"
      size="small"
      dataSource={devices}
      pagination={{ pageSize: 20 }}
      columns={[
        { title: t("mindpool.admin.user"), dataIndex: "user_label" },
        { title: t("mindpool.enroll.computer"), dataIndex: "name" },
        {
          title: t("mindpool.admin.mode"),
          dataIndex: "mode",
          render: (v?: string) => t(`mindpool.mode.navLabel.${v || "work"}`),
        },
        { title: t("mindpool.enroll.system"), dataIndex: "os" },
        { title: t("mindpool.enroll.version"), dataIndex: "client_version" },
        {
          title: t("mindpool.admin.state"),
          dataIndex: "status",
          render: (s: string) => (
            <Tag color={s === "active" ? "green" : "red"}>{t(`mindpool.admin.deviceState.${s}`, { defaultValue: s })}</Tag>
          ),
        },
        { title: t("mindpool.admin.lastSeen"), dataIndex: "last_seen_at", render: ts },
        {
          title: "",
          key: "act",
          render: (_: unknown, d: Device) =>
            d.status === "active" ? (
              <Popconfirm title={t("mindpool.admin.revokeConfirm")} onConfirm={() => void revoke(d.device_id)}>
                <Button size="small" danger>
                  {t("mindpool.admin.revoke")}
                </Button>
              </Popconfirm>
            ) : null,
        },
      ]}
    />
  );

  const resolvedIds = policy?.resolved_models.map((m) => m.id) ?? [];
  const policyTab = policy ? (
    <Form form={form} layout="vertical" style={{ maxWidth: 640 }}>
      <Form.Item name="models" label={t("mindpool.admin.models")} extra={t("mindpool.admin.modelsHint")}>
        <Select
          mode="multiple"
          options={policy.available_models.map((m) => ({
            value: modelKey(m),
            label: `${m.name || m.model}（${m.provider}）`,
          }))}
        />
      </Form.Item>
      <FallbackFields available={policy.available_models} />
      <Form.Item name="default_model" label={t("mindpool.admin.defaultModel")}>
        <Select allowClear options={resolvedIds.map((id) => ({ value: id, label: id }))} />
      </Form.Item>
      <Form.Item name="daily_token_quota" label={t("mindpool.admin.quota")} extra={t("mindpool.admin.quotaHint")}>
        <InputNumber min={0} step={10000} style={{ width: 200 }} />
      </Form.Item>
      <Form.Item name="calls_per_minute" label={t("mindpool.rate.label")} extra={t("mindpool.rate.hint")}>
        <InputNumber min={0} max={10000} style={{ width: 200 }} />
      </Form.Item>
      <Form.Item name="record_level" label={t("mindpool.work.recordLevel")}>
        <Select
          options={["metadata", "summary", "full"].map((v) => ({ value: v, label: t(`mindpool.work.record.${v}`) }))}
        />
      </Form.Item>
      <Form.Item name="retention_days" label={t("mindpool.admin.retention")} extra={t("mindpool.admin.retentionHint")}>
        <InputNumber min={0} max={3650} style={{ width: 200 }} />
      </Form.Item>
      <Form.Item name="redact_patterns" label={t("mindpool.admin.redact")} extra={t("mindpool.admin.redactHint")}>
        <Input.TextArea rows={3} style={{ fontFamily: "monospace" }} />
      </Form.Item>
      <Form.Item name="notice_text" label={t("mindpool.admin.notice")} extra={t("mindpool.admin.noticeHint")}>
        <Input.TextArea rows={5} />
      </Form.Item>
      <Form.Item name="ask_again" label={t("mindpool.admin.askAgain")} valuePropName="checked">
        <Switch />
      </Form.Item>
      <Form.Item name="approval_tools" label={t("mindpool.admin.approvalTools")} extra={t("mindpool.admin.approvalHint")}>
        <Input />
      </Form.Item>
      <WorkRulesFields modelIds={resolvedIds.filter((id) => id !== "auto")} connectors={policy.connector_kinds} />
      <Form.Item name="watermark" label={t("mindpool.marks.watermark")} extra={t("mindpool.marks.watermarkHint")} valuePropName="checked">
        <Switch />
      </Form.Item>
      <Form.Item name="banner" label={t("mindpool.marks.bannerSwitch")} valuePropName="checked">
        <Switch />
      </Form.Item>
      <Form.Item name="banner_text" label={t("mindpool.marks.bannerText")} extra={t("mindpool.marks.bannerTextHint")}>
        <Input maxLength={200} />
      </Form.Item>
      <Form.Item name="live_view" label={t("mindpool.live.adminSwitch")} extra={t("mindpool.live.adminHint")} valuePropName="checked">
        <Switch />
      </Form.Item>
      <Form.Item name="refresh_seconds" label={t("mindpool.admin.refresh")}>
        <InputNumber min={30} max={86400} style={{ width: 200 }} />
      </Form.Item>
      <Form.Item name="min_client_version" label={t("mindpool.admin.minVersion")}>
        <Input style={{ width: 200 }} />
      </Form.Item>
      <Form.Item name="lock_model_settings" label={t("mindpool.admin.lock")} valuePropName="checked">
        <Switch />
      </Form.Item>
      <Button type="primary" loading={saving} onClick={() => void save()}>
        {t("mindpool.admin.save", { version: policy.version + 1 })}
      </Button>
    </Form>
  ) : null;

  const usageTab = (
    <>
      <Select
        value={days}
        style={{ width: 140, marginBottom: 12 }}
        onChange={setDays}
        options={[1, 7, 30, 90].map((d) => ({ value: d, label: t("mindpool.admin.days", { count: d }) }))}
      />
      <Table<UsageRow>
        rowKey={(r) => `${r.user_id}-${r.project_alias}-${r.model}-${r.mode ?? "work"}-${r.own_key ? "own" : "company"}`}
        size="small"
        dataSource={usage}
        pagination={{ pageSize: 50 }}
        columns={[
          { title: t("mindpool.admin.user"), dataIndex: "user_label" },
          { title: t("mindpool.admin.project"), dataIndex: "project_alias", render: (v: string) => v || "—" },
          { title: t("mindpool.admin.model"), dataIndex: "model" },
          {
            title: t("mindpool.admin.keySource"),
            dataIndex: "own_key",
            render: (v?: boolean) =>
              v ? <Tag color="orange">{t("mindpool.admin.keyOwn")}</Tag> : t("mindpool.admin.keyCompany"),
          },
          {
            title: t("mindpool.admin.mode"),
            dataIndex: "mode",
            render: (v?: string) => t(`mindpool.mode.navLabel.${v || "work"}`),
          },
          { title: t("mindpool.admin.calls"), dataIndex: "calls" },
          { title: t("mindpool.admin.tokens"), dataIndex: "total_tokens", render: (v: number) => v.toLocaleString() },
          { title: t("mindpool.admin.errors"), dataIndex: "errors" },
        ]}
      />
    </>
  );

  const sessionsTab = (
    <Table<SessionRow>
      rowKey={(r) => `${r.device_id}-${r.session_id}`}
      size="small"
      dataSource={sessions}
      pagination={{ pageSize: 50 }}
      columns={[
        { title: t("mindpool.admin.user"), dataIndex: "user_label" },
        { title: t("mindpool.admin.project"), dataIndex: "project_alias", render: (v: string) => v || "—" },
        { title: t("mindpool.admin.registered"), dataIndex: "created_at", render: ts },
        { title: t("mindpool.admin.ticketUntil"), dataIndex: "expires_at", render: ts },
        { title: t("mindpool.admin.calls"), dataIndex: "calls" },
        { title: t("mindpool.admin.tokens"), dataIndex: "total_tokens", render: (v: number) => v.toLocaleString() },
      ]}
    />
  );

  const people = Array.from(
    new Map(devices.map((d) => [d.user_id, d.user_label ?? `#${d.user_id}`])).entries(),
  ).map(([id, label]) => ({ id, label }));

  if (!access) return null;
  const may = (...duties: Duty[]) => duties.some((d) => access.duties.includes(d));
  const all: { key: string; label: string; for: Duty[]; children: React.ReactNode }[] = [
    { key: "overview", label: t("mindpool.ops.overviewTab"), for: ["system", "audit", "business"], children: <OverviewTab /> },
    { key: "health", label: t("mindpool.health.tab"), for: ["system", "audit"], children: <HealthTab /> },
    { key: "devices", label: t("mindpool.admin.tabs.devices"), for: ["system", "audit", "business"], children: devicesTab },
    { key: "policy", label: t("mindpool.admin.tabs.policy"), for: ["system"], children: policyTab },
    { key: "personal", label: t("mindpool.admin.tabs.personal"), for: ["system"], children: <PersonalPolicyTab /> },
    { key: "org", label: t("mindpool.org.tab"), for: ["system"], children: <OrgTab /> },
    { key: "departments", label: t("mindpool.dept.tab"), for: ["business"], children: <DepartmentsTab /> },
    { key: "alerts", label: t("mindpool.dept.alertsTab"), for: ["business"], children: <AlertsTab /> },
    { key: "usage", label: t("mindpool.admin.tabs.usage"), for: ["system", "audit", "business"], children: usageTab },
    { key: "sessions", label: t("mindpool.admin.tabs.sessions"), for: ["system", "audit"], children: sessionsTab },
    {
      key: "records",
      label: t("mindpool.admin.tabs.records"),
      for: ["audit"],
      children: <RecordsView scope="admin" users={people} />,
    },
    { key: "insights", label: t("mindpool.admin.tabs.insights"), for: ["business"], children: <InsightsTab /> },
    { key: "catalog", label: t("mindpool.admin.tabs.catalog"), for: ["business"], children: <CatalogTab /> },
    { key: "submissions", label: t("mindpool.ops.submissionsTab"), for: ["business"], children: <SubmissionsTab /> },
    { key: "feedback", label: t("mindpool.ops.feedbackTab"), for: ["business"], children: <FeedbackTab /> },
    { key: "jobs", label: t("mindpool.collab.jobsTab"), for: ["business"], children: <JobsTab /> },
    { key: "sources", label: t("mindpool.collab.sourcesTab"), for: ["business"], children: <DocSourcesTab /> },
    { key: "twins", label: t("mindpool.twin.tab"), for: ["business"], children: <TwinsTab /> },
    {
      key: "dlp",
      label: t("mindpool.compliance.tabs.dlp"),
      for: ["system", "audit"],
      children: (
        <>
          <DlpRulesPanel readOnly={!may("system")} />
          {may("audit") ? <DlpEventsPanel users={people} /> : null}
        </>
      ),
    },
    { key: "audit", label: t("mindpool.compliance.tabs.audit"), for: ["audit"], children: <AuditTab /> },
    { key: "spot", label: t("mindpool.compliance.tabs.spot"), for: ["audit"], children: <SpotChecksTab /> },
    { key: "archives", label: t("mindpool.collab.archivesTab"), for: ["audit"], children: <ArchivesAuditTab /> },
    { key: "privacy", label: t("mindpool.privacy.tab"), for: ["system"], children: <PrivacyTab /> },
    { key: "storage", label: t("mindpool.reliability.storageTab"), for: ["system"], children: <StorageTab /> },
    { key: "releases", label: t("mindpool.admin.tabs.releases"), for: ["system"], children: <ReleasesTab /> },
    {
      key: "access",
      label: t("mindpool.compliance.tabs.access"),
      for: ["system", "audit", "business"],
      children: <AccessTab />,
    },
  ];

  return (
    <PageShell title={t("mindpool.admin.title")} subtitle={t("mindpool.admin.subtitle")}>
      {access.needs_mfa ? (
        <Alert type="warning" showIcon message={t("mindpool.compliance.mfa.needed")} description={t("mindpool.compliance.mfa.how")} />
      ) : access.duties.length ? (
        <Tabs
          destroyInactiveTabPane
          items={all.filter((tab) => may(...tab.for)).map(({ key, label, children }) => ({ key, label, children }))}
          tabBarExtraContent={
            access.separated ? access.duties.map((d) => <Tag key={d}>{t(`mindpool.compliance.duty.${d}`)}</Tag>) : null
          }
        />
      ) : (
        <Alert type="info" showIcon message={t("mindpool.compliance.access.none")} />
      )}
    </PageShell>
  );
}
