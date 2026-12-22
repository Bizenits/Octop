/** Company server admin: what each department (user group) sets differently, its budget and managers. */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Drawer, Form, Input, InputNumber, Radio, Select, Space, Switch, Table, Tag, Typography } from "antd";
import {
  serverApi,
  type Department,
  type DepartmentConfig,
  type DepartmentsView,
  type PolicyOverride,
} from "../mindpool/api";
import ModelSelect from "./ModelSelect";
import CompanyQuota from "./CompanyQuota";
import ExceptionsPanel from "./ExceptionsPanel";
import "../i18n";

const text = (err: unknown) => (err instanceof Error ? err.message : String(err));
const isSet = (v: unknown) => v !== null && v !== undefined;
const words = (v: string) => v.split(/[,，\s]+/).filter(Boolean);

/** A setting with a switch: off keeps the company's value. */
function Own({
  label,
  on,
  onToggle,
  children,
}: {
  label: string;
  on: boolean;
  onToggle: (on: boolean) => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const head = (
    <Space>
      {label}
      <Switch size="small" checked={on} onChange={onToggle} aria-label={`${label} ${t("mindpool.dept.override")}`} />
      {on ? null : <Typography.Text type="secondary">{t("mindpool.dept.ownNone")}</Typography.Text>}
    </Space>
  );
  return on ? <Form.Item label={head}>{children}</Form.Item> : <div style={{ marginBottom: 16 }}>{head}</div>;
}

export function OverrideFields({
  view,
  value,
  onChange,
  work,
}: {
  view: DepartmentsView;
  value: PolicyOverride;
  onChange: (v: PolicyOverride) => void;
  work: boolean;
}) {
  const { t } = useTranslation();
  const set = (patch: PolicyOverride) => onChange({ ...value, ...patch });
  return (
    <>
      <Own label={t("mindpool.dept.models")} on={isSet(value.models)} onToggle={(on) => set({ models: on ? [] : null })}>
        <ModelSelect available={view.available_models} value={value.models ?? []} onChange={(models) => set({ models })} />
      </Own>
      <Own
        label={t("mindpool.dept.defaultModel")}
        on={isSet(value.default_model)}
        onToggle={(on) => set({ default_model: on ? "" : null })}
      >
        <Select
          allowClear
          value={value.default_model || undefined}
          onChange={(v?: string) => set({ default_model: v ?? "" })}
          options={["auto", ...view.available_models.map((m) => m.model)].map((m) => ({ value: m, label: m }))}
        />
      </Own>
      <Own
        label={t("mindpool.dept.dailyQuota")}
        on={isSet(value.daily_token_quota)}
        onToggle={(on) => set({ daily_token_quota: on ? 0 : null })}
      >
        <InputNumber
          min={0}
          step={10000}
          style={{ width: 200 }}
          value={value.daily_token_quota ?? 0}
          onChange={(v) => set({ daily_token_quota: v ?? 0 })}
        />
      </Own>
      <Own
        label={t("mindpool.dept.callsPerMinute")}
        on={isSet(value.calls_per_minute)}
        onToggle={(on) => set({ calls_per_minute: on ? 0 : null })}
      >
        <InputNumber
          min={0}
          max={10000}
          style={{ width: 200 }}
          value={value.calls_per_minute ?? 0}
          onChange={(v) => set({ calls_per_minute: v ?? 0 })}
        />
      </Own>
      <Own
        label={t("mindpool.dept.approvalTools")}
        on={isSet(value.approval_tools)}
        onToggle={(on) => set({ approval_tools: on ? ["delete"] : null })}
      >
        <Input
          defaultValue={(value.approval_tools ?? []).join(", ")}
          onChange={(e) => set({ approval_tools: words(e.target.value) })}
        />
      </Own>
      {work ? (
        <Own
          label={t("mindpool.dept.connectors")}
          on={isSet(value.connector_access)}
          onToggle={(on) => set({ connector_access: on ? "listed" : null, connectors: on ? [] : null })}
        >
          <Radio.Group
            style={{ marginBottom: 8 }}
            value={value.connector_access}
            onChange={(e) => set({ connector_access: e.target.value })}
            options={["all", "listed"].map((v) => ({ value: v, label: t(`mindpool.rules.${v}`) }))}
          />
          {value.connector_access === "listed" ? (
            <Select
              mode="multiple"
              style={{ width: "100%" }}
              optionFilterProp="label"
              value={value.connectors ?? []}
              onChange={(connectors: string[]) => set({ connectors })}
              options={view.connector_kinds.map((c) => ({ value: c.kind, label: c.label }))}
            />
          ) : null}
        </Own>
      ) : null}
    </>
  );
}

/** Which settings a department changes, for the list. */
export function changes(o: PolicyOverride): string[] {
  const names: [keyof PolicyOverride, string][] = [
    ["models", "models"],
    ["default_model", "defaultModel"],
    ["daily_token_quota", "dailyQuota"],
    ["calls_per_minute", "callsPerMinute"],
    ["approval_tools", "approvalTools"],
    ["connector_access", "connectors"],
  ];
  return names.filter(([k]) => isSet(o[k])).map(([, label]) => label);
}

export default function DepartmentsTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<DepartmentsView | null>(null);
  const [open, setOpen] = useState<Department | null>(null);
  const [draft, setDraft] = useState<DepartmentConfig | null>(null);
  const [saving, setSaving] = useState(false);

  const run = useCallback(
    async (fn: () => Promise<DepartmentsView>) => {
      try {
        setView(await fn());
        return true;
      } catch (err) {
        message.error(text(err));
        return false;
      }
    },
    [message],
  );

  useEffect(() => {
    void run(serverApi.departments);
  }, [run]);

  const rows = view?.departments ?? [];
  const move = (i: number, by: number) => {
    const ids = rows.map((d) => d.group_id);
    [ids[i], ids[i + by]] = [ids[i + by], ids[i]];
    void run(() => serverApi.orderDepartments(ids));
  };
  const save = async () => {
    if (!open || !draft) return;
    setSaving(true);
    if (await run(() => serverApi.saveDepartment(open.group_id, draft))) {
      message.success(t("mindpool.dept.saved"));
      setOpen(null);
    }
    setSaving(false);
  };
  const label = (id: number) => view?.users.find((u) => u.id === id)?.label ?? `#${id}`;

  const saveCompany = async (quota: number) => {
    if (await run(() => serverApi.saveCompanyQuota(quota))) message.success(t("mindpool.dept.companySaved"));
  };

  return (
    <>
      {view ? <CompanyQuota value={view.company} onSave={saveCompany} /> : null}
      <Typography.Paragraph type="secondary">{t("mindpool.dept.explain")}</Typography.Paragraph>
      <Table<Department>
        rowKey="group_id"
        size="small"
        pagination={false}
        dataSource={rows}
        locale={{ emptyText: t("mindpool.dept.empty") }}
        columns={[
          { title: t("mindpool.dept.name"), dataIndex: "name" },
          { title: t("mindpool.dept.members"), dataIndex: "members", width: 80 },
          {
            title: t("mindpool.dept.managers"),
            key: "managers",
            render: (_: unknown, d: Department) => d.config.managers.map(label).join("、") || "—",
          },
          {
            title: t("mindpool.dept.monthUsage"),
            key: "usage",
            render: (_: unknown, d: Department) => {
              const quota = d.config.monthly_token_quota;
              const used = d.used_this_month.toLocaleString();
              return quota ? `${used} / ${quota.toLocaleString()}` : used;
            },
          },
          {
            title: t("mindpool.dept.own"),
            key: "own",
            render: (_: unknown, d: Department) => {
              const short = (c: string) => t(`mindpool.dept.${c}`).replace(/\s*[（(].*[）)]/, "");
              const tags = [
                ...changes(d.config.work).map((c) => `${t("mindpool.dept.work")} · ${short(c)}`),
                ...changes(d.config.personal).map((c) => `${t("mindpool.dept.personal")} · ${short(c)}`),
              ];
              return tags.length ? tags.map((x) => <Tag key={x}>{x}</Tag>) : t("mindpool.dept.ownNone");
            },
          },
          {
            title: "",
            key: "act",
            width: 200,
            render: (_: unknown, d: Department, i: number) => (
              <Space size={4}>
                <Button size="small" onClick={() => { setOpen(d); setDraft(d.config); }}>
                  {t("mindpool.dept.edit")}
                </Button>
                <Button size="small" type="text" disabled={i === 0} onClick={() => move(i, -1)}>
                  {t("mindpool.dept.up")}
                </Button>
                <Button size="small" type="text" disabled={i === rows.length - 1} onClick={() => move(i, 1)}>
                  {t("mindpool.dept.down")}
                </Button>
              </Space>
            ),
          },
        ]}
      />
      <Drawer
        open={!!open}
        width={560}
        destroyOnClose
        title={open?.name}
        onClose={() => setOpen(null)}
        extra={
          <Button type="primary" loading={saving} onClick={() => void save()}>
            {t("mindpool.dept.save")}
          </Button>
        }
      >
        {view && draft ? (
          <Form layout="vertical">
            <Form.Item label={t("mindpool.dept.managers")} extra={t("mindpool.dept.managersHint")}>
              <Select
                mode="multiple"
                optionFilterProp="label"
                value={draft.managers}
                onChange={(managers: number[]) => setDraft({ ...draft, managers })}
                options={view.users.map((u) => ({ value: u.id, label: u.label }))}
              />
            </Form.Item>
            <Form.Item label={t("mindpool.dept.monthQuota")} extra={t("mindpool.dept.monthQuotaHint")}>
              <InputNumber
                min={0}
                step={100000}
                style={{ width: 200 }}
                value={draft.monthly_token_quota}
                onChange={(v) => setDraft({ ...draft, monthly_token_quota: v ?? 0 })}
              />
            </Form.Item>
            <Typography.Title level={5}>{t("mindpool.dept.work")}</Typography.Title>
            <OverrideFields view={view} work value={draft.work} onChange={(work) => setDraft({ ...draft, work })} />
            <Typography.Title level={5}>{t("mindpool.dept.personal")}</Typography.Title>
            <OverrideFields
              view={view}
              work={false}
              value={draft.personal}
              onChange={(personal) => setDraft({ ...draft, personal })}
            />
          </Form>
        ) : null}
      </Drawer>
      {view ? <ExceptionsPanel view={view} /> : null}
    </>
  );
}
