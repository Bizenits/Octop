/** Employee: what the content check found in my own calls, and appeals. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Input, Modal, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { complianceApi, errorText, type DlpEvent } from "./api";
import { LevelTag, StatusTag } from "./tags";
import "../i18n";

const PAGE = 10;

export default function MyDlpPanel() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<{ total: number; rows: DlpEvent[] } | null>(null);
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<DlpEvent | null>(null);
  const [reason, setReason] = useState("");

  const load = useCallback(async () => {
    try {
      setView(await complianceApi.myEvents(PAGE, (page - 1) * PAGE));
    } catch (err) {
      message.error(errorText(err));
    }
  }, [message, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const appeal = async () => {
    if (!open) return;
    try {
      await complianceApi.appeal(open.id, reason);
      message.success(t("mindpool.compliance.mine.sent"));
      setOpen(null);
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  return (
    <>
      <Typography.Title level={5} style={{ marginTop: 32 }}>
        {t("mindpool.compliance.mine.title")}
      </Typography.Title>
      <Typography.Paragraph type="secondary">{t("mindpool.compliance.mine.explain")}</Typography.Paragraph>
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
          {
            title: t("mindpool.compliance.dlp.rule"),
            key: "rule",
            width: 220,
            render: (_: unknown, r) => (
              <>
                <LevelTag level={r.level} />
                {r.rule_name} × {r.hits}
              </>
            ),
          },
          { title: t("mindpool.compliance.events.context"), key: "context", render: (_: unknown, r) => (
              <>
                {r.background ? <Tag>{t("mindpool.compliance.events.background")}</Tag> : null}
                {r.context || "—"}
              </>
            ),
          },
          {
            title: t("mindpool.admin.state"),
            key: "status",
            width: 220,
            render: (_: unknown, r) => (
              <>
                <StatusTag status={r.status} />
                {r.note}
              </>
            ),
          },
          {
            title: "",
            key: "act",
            width: 80,
            render: (_: unknown, r) =>
              r.status === "open" && r.level !== "remind" && !r.background ? (
                <Button
                  size="small"
                  onClick={() => {
                    setReason("");
                    setOpen(r);
                  }}
                >
                  {t("mindpool.compliance.mine.appeal")}
                </Button>
              ) : null,
          },
        ]}
      />
      <Modal
        open={!!open}
        title={t("mindpool.compliance.mine.appealTitle", { rule: open?.rule_name })}
        onCancel={() => setOpen(null)}
        onOk={() => void appeal()}
        okText={t("mindpool.compliance.mine.appeal")}
        okButtonProps={{ disabled: reason.trim().length < 2 }}
      >
        <Typography.Paragraph type="secondary">{t("mindpool.compliance.mine.appealHint")}</Typography.Paragraph>
        <Input.TextArea rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Modal>
    </>
  );
}
