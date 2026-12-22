/** Company server admin: who changed what on this server. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Select, Table, Typography } from "antd";
import dayjs from "dayjs";
import { serverApi, type AdminOperation, type Paged } from "../mindpool/api";
import "../i18n";

const PAGE = 20;

function valueText(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (Array.isArray(v)) return v.map((x) => x?.id ?? x?.pattern ?? valueText(x)).join("、") || "—";
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

export default function OperationsPanel() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<Paged<AdminOperation> & { people: { id: number; label: string }[] }>();
  const [page, setPage] = useState(1);
  const [who, setWho] = useState<number | undefined>();

  const load = useCallback(async () => {
    try {
      setView(await serverApi.adminLog(PAGE, (page - 1) * PAGE, who));
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  }, [message, page, who]);

  useEffect(() => {
    void load();
  }, [load]);

  const field = (name: string) => {
    const parts = name.split(".");
    return parts.map((p) => t(`mindpool.log.fields.${p}`, { defaultValue: p })).join(" · ");
  };
  const show = (v: unknown) =>
    typeof v === "boolean" || typeof v === "string"
      ? t(`mindpool.log.values.${v}`, { defaultValue: valueText(v) })
      : valueText(v);
  const change = (c: AdminOperation["changes"][number]) => {
    if (c.after === "…" || c.before === "…") return t("mindpool.log.edited", { field: field(c.field) });
    const after = `${field(c.field)}：${show(c.after)}`;
    return c.before === null ? after : `${field(c.field)}：${show(c.before)} → ${show(c.after)}`;
  };

  return (
    <>
      <h4>{t("mindpool.log.title")}</h4>
      <Typography.Paragraph type="secondary">{t("mindpool.log.explain")}</Typography.Paragraph>
      <Select
        allowClear
        style={{ width: 200, marginBottom: 12 }}
        placeholder={t("mindpool.log.everyone")}
        value={who}
        onChange={(v?: number) => {
          setWho(v);
          setPage(1);
        }}
        options={(view?.people ?? []).map((p) => ({ value: p.id, label: p.label }))}
      />
      <Table<AdminOperation>
        rowKey="id"
        size="small"
        dataSource={view?.rows ?? []}
        locale={{ emptyText: t("mindpool.log.none") }}
        pagination={{ current: page, pageSize: PAGE, total: view?.total ?? 0, onChange: setPage, showSizeChanger: false }}
        columns={[
          {
            title: t("mindpool.records.time"),
            dataIndex: "ts",
            width: 150,
            render: (v: number) => dayjs.unix(v).format("YYYY-MM-DD HH:mm"),
          },
          { title: t("mindpool.privacy.by"), dataIndex: "user_label", width: 140 },
          {
            title: t("mindpool.admin.action"),
            dataIndex: "action",
            width: 220,
            render: (v: string) => t(`mindpool.log.actions.${v}`, { defaultValue: v }),
          },
          { title: t("mindpool.log.target"), dataIndex: "target", width: 180, render: (v: string) => v || "—" },
          {
            title: t("mindpool.log.changes"),
            dataIndex: "changes",
            render: (list: AdminOperation["changes"]) =>
              list.length ? list.map((c) => <div key={c.field}>{change(c)}</div>) : "—",
          },
        ]}
      />
    </>
  );
}
