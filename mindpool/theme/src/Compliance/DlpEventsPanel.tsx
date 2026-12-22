/** Auditor: what the content check found, and employees' appeals. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Input, Modal, Select, Space, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { LEVELS, complianceApi, errorText, type DlpEvent } from "./api";
import { LevelTag, StatusTag } from "./tags";
import "../i18n";

const PAGE = 20;

export default function DlpEventsPanel({ users }: { users: { id: number; label: string }[] }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<{ total: number; waiting: number; rows: DlpEvent[] } | null>(null);
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState<{ user_id?: number; level?: string; status?: string }>({});
  const [open, setOpen] = useState<DlpEvent | null>(null);
  const [note, setNote] = useState("");

  const load = useCallback(async () => {
    try {
      setView(await complianceApi.events({ ...filter, limit: PAGE, offset: (page - 1) * PAGE }));
    } catch (err) {
      message.error(errorText(err));
    }
  }, [filter, message, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const pick = (next: typeof filter) => {
    setFilter({ ...filter, ...next });
    setPage(1);
  };
  const decide = async (allow: boolean) => {
    if (!open) return;
    try {
      await complianceApi.decide(open.id, allow, note);
      setOpen(null);
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  return (
    <>
      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.compliance.events.title")}
        {view?.waiting ? `（${t("mindpool.compliance.events.waiting", { count: view.waiting })}）` : ""}
      </Typography.Title>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 860 }}>
        {t("mindpool.compliance.events.explain")}
      </Typography.Paragraph>
      <Space wrap style={{ marginBottom: 12 }}>
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          style={{ width: 180 }}
          placeholder={t("mindpool.records.allPeople")}
          onChange={(v?: number) => pick({ user_id: v })}
          options={users.map((u) => ({ value: u.id, label: u.label }))}
        />
        <Select
          allowClear
          style={{ width: 140 }}
          placeholder={t("mindpool.compliance.events.anyLevel")}
          onChange={(v?: string) => pick({ level: v })}
          options={LEVELS.map((v) => ({ value: v, label: t(`mindpool.compliance.level.${v}`) }))}
        />
        <Select
          allowClear
          style={{ width: 160 }}
          placeholder={t("mindpool.compliance.events.anyStatus")}
          onChange={(v?: string) => pick({ status: v })}
          options={["open", "appealed", "allowed", "upheld"].map((v) => ({
            value: v,
            label: t(`mindpool.compliance.status.${v}`),
          }))}
        />
      </Space>
      <Table<DlpEvent>
        rowKey="id"
        size="small"
        dataSource={view?.rows ?? []}
        locale={{ emptyText: t("mindpool.compliance.events.none") }}
        pagination={{ current: page, pageSize: PAGE, total: view?.total ?? 0, onChange: setPage, showSizeChanger: false }}
        columns={[
          {
            title: t("mindpool.records.time"),
            dataIndex: "last_ts",
            width: 150,
            render: (v: number) => dayjs.unix(v).format("YYYY-MM-DD HH:mm"),
          },
          { title: t("mindpool.admin.user"), dataIndex: "user_label", width: 120 },
          {
            title: t("mindpool.admin.mode"),
            dataIndex: "mode",
            width: 90,
            render: (v: string) => t(`mindpool.mode.navLabel.${v}`),
          },
          {
            title: t("mindpool.compliance.dlp.rule"),
            key: "rule",
            width: 200,
            render: (_: unknown, r) => (
              <>
                <LevelTag level={r.level} />
                {r.rule_name} × {r.hits}
              </>
            ),
          },
          {
            title: t("mindpool.compliance.events.context"),
            key: "context",
            render: (_: unknown, r) => (
              <>
                {r.background ? <Tag>{t("mindpool.compliance.events.background")}</Tag> : null}
                {r.context || <Typography.Text type="secondary">{t("mindpool.compliance.events.noContext")}</Typography.Text>}
                {r.appeal ? <div>{t("mindpool.compliance.events.appeal", { text: r.appeal })}</div> : null}
                {r.note ? <div>{t("mindpool.compliance.events.note", { text: r.note })}</div> : null}
              </>
            ),
          },
          {
            title: t("mindpool.admin.state"),
            key: "status",
            width: 120,
            render: (_: unknown, r) => <StatusTag status={r.status} />,
          },
          {
            title: "",
            key: "act",
            width: 90,
            render: (_: unknown, r) =>
              r.level === "remind" || r.background ? null : (
                <Button
                  size="small"
                  type={r.status === "appealed" ? "primary" : "default"}
                  onClick={() => {
                    setNote("");
                    setOpen(r);
                  }}
                >
                  {t("mindpool.compliance.events.decide")}
                </Button>
              ),
          },
        ]}
      />
      <Modal
        open={!!open}
        title={t("mindpool.compliance.events.decideTitle", { user: open?.user_label, rule: open?.rule_name })}
        onCancel={() => setOpen(null)}
        footer={
          <>
            <Button onClick={() => void decide(false)}>{t("mindpool.compliance.events.uphold")}</Button>
            <Button type="primary" onClick={() => void decide(true)}>
              {t("mindpool.compliance.events.allow")}
            </Button>
          </>
        }
      >
        {open?.context ? <Typography.Paragraph>{open.context}</Typography.Paragraph> : null}
        {open?.appeal ? (
          <Typography.Paragraph>{t("mindpool.compliance.events.appeal", { text: open.appeal })}</Typography.Paragraph>
        ) : null}
        <Typography.Paragraph type="secondary">{t("mindpool.compliance.events.decideHint")}</Typography.Paragraph>
        <Input.TextArea
          rows={2}
          maxLength={500}
          value={note}
          placeholder={t("mindpool.compliance.events.notePlaceholder")}
          onChange={(e) => setNote(e.target.value)}
        />
      </Modal>
    </>
  );
}
