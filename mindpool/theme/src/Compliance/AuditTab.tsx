/** Auditor: one search over changes, views, deletions, confirmations and Octop's own log. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, DatePicker, Select, Space, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import AccessLog from "../Knowledge/AccessLog";
import { complianceApi, errorText, type AuditQuery, type AuditRow } from "./api";
import "../i18n";

const PAGE = 20;
const KINDS = ["change", "view", "erasure", "consent", "system"];

function valueText(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (Array.isArray(v)) return v.map((x) => x?.name ?? x?.id ?? x?.pattern ?? valueText(x)).join("、") || "—";
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

export default function AuditTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<Awaited<ReturnType<typeof complianceApi.audit>> | null>(null);
  const [q, setQ] = useState<AuditQuery>({});
  const [page, setPage] = useState(1);

  const load = useCallback(async () => {
    try {
      setView(await complianceApi.audit({ ...q, limit: PAGE, offset: (page - 1) * PAGE }));
    } catch (err) {
      message.error(errorText(err));
    }
  }, [message, page, q]);

  useEffect(() => {
    void load();
  }, [load]);

  const pick = (next: AuditQuery) => {
    setQ({ ...q, ...next });
    setPage(1);
  };
  const action = (kind: string, name: string) => {
    const key =
      kind === "change"
        ? `mindpool.log.actions.${name}`
        : kind === "view"
          ? `mindpool.admin.viewAction.${name}`
          : kind === "system"
            ? `mindpool.compliance.audit.system.${name.replaceAll(".", "_")}`
            : `mindpool.compliance.audit.single.${kind}`;
    return t(key, { defaultValue: name });
  };
  const field = (name: string) =>
    name
      .split(".")
      .map((p) => t(`mindpool.log.fields.${p}`, { defaultValue: p }))
      .join(" · ");
  const show = (v: unknown) =>
    typeof v === "boolean" || typeof v === "string"
      ? t(`mindpool.log.values.${v}`, { defaultValue: valueText(v) })
      : valueText(v);
  const change = (c: AuditRow["changes"][number]) => {
    if (c.after === "…" || c.before === "…") return t("mindpool.log.edited", { field: field(c.field) });
    const after = `${field(c.field)}：${show(c.after)}`;
    return c.before === null ? after : `${field(c.field)}：${show(c.before)} → ${show(c.after)}`;
  };
  const people = (view?.people ?? []).map((p) => ({ value: p.id, label: p.label }));
  const actions = (view?.actions ?? []).filter((a) => !q.kind || a.kind === q.kind);

  return (
    <>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 860 }}>
        {t("mindpool.compliance.audit.explain")}
      </Typography.Paragraph>
      <Space wrap style={{ marginBottom: 12 }}>
        <Select
          allowClear
          style={{ width: 170 }}
          placeholder={t("mindpool.compliance.audit.anyKind")}
          value={q.kind}
          onChange={(v?: string) => pick({ kind: v, action: undefined })}
          options={KINDS.map((k) => ({ value: k, label: t(`mindpool.compliance.audit.kinds.${k}`) }))}
        />
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          style={{ width: 170 }}
          placeholder={t("mindpool.compliance.audit.actor")}
          value={q.actor}
          onChange={(v?: number) => pick({ actor: v })}
          options={people}
        />
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          style={{ width: 170 }}
          placeholder={t("mindpool.compliance.audit.subject")}
          value={q.subject}
          onChange={(v?: number) => pick({ subject: v })}
          options={people}
        />
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          style={{ width: 220 }}
          placeholder={t("mindpool.compliance.audit.anyAction")}
          value={q.action}
          onChange={(v?: string) => pick({ action: v })}
          options={actions.map((a) => ({ value: a.action, label: action(a.kind, a.action) }))}
        />
        <DatePicker.RangePicker
          onChange={(range) =>
            pick({
              since: range?.[0]?.startOf("day").unix(),
              until: range?.[1]?.add(1, "day").startOf("day").unix(),
            })
          }
        />
      </Space>
      <Table<AuditRow>
        rowKey="id"
        size="small"
        dataSource={view?.rows ?? []}
        locale={{ emptyText: t("mindpool.compliance.audit.none") }}
        pagination={{ current: page, pageSize: PAGE, total: view?.total ?? 0, onChange: setPage, showSizeChanger: false }}
        columns={[
          {
            title: t("mindpool.records.time"),
            dataIndex: "ts",
            width: 160,
            render: (v: number) => dayjs.unix(v).format("YYYY-MM-DD HH:mm:ss"),
          },
          {
            title: t("mindpool.compliance.audit.kind"),
            dataIndex: "kind",
            width: 120,
            render: (v: string) => <Tag>{t(`mindpool.compliance.audit.kinds.${v}`)}</Tag>,
          },
          { title: t("mindpool.compliance.audit.actor"), dataIndex: "actor", width: 130 },
          {
            title: t("mindpool.admin.action"),
            key: "action",
            width: 190,
            render: (_: unknown, r) => action(r.kind, r.action),
          },
          {
            title: t("mindpool.compliance.audit.subject"),
            dataIndex: "subject",
            width: 130,
            render: (v: string, r) => v || (r.kind === "view" ? t("mindpool.records.allPeople") : "—"),
          },
          {
            title: t("mindpool.compliance.audit.detail"),
            key: "detail",
            render: (_: unknown, r) => (
              <div style={{ wordBreak: "break-word" }}>
                {r.target ? <div>{r.kind === "consent" ? t("mindpool.compliance.audit.version", { version: r.target }) : r.target}</div> : null}
                {r.changes.map((c) => (
                  <div key={c.field}>{change(c)}</div>
                ))}
                {r.detail ? <Typography.Text type="secondary">{r.detail}</Typography.Text> : null}
              </div>
            ),
          },
        ]}
      />
      <AccessLog scope="admin" />
    </>
  );
}
