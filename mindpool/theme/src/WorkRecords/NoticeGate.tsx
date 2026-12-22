/**
 * Work mode: before the AI can be used, the employee reads what the company
 * records and confirms it. Shown over every page while a confirmation is due.
 */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Modal, Typography } from "antd";
import { workApi } from "../mindpool/api";
import { cachedRole } from "../mindpool/role";
import { useWorkStatus } from "../WorkMode/useWorkStatus";
import "../i18n";

function Gate() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const { status, reload } = useWorkStatus();
  const [busy, setBusy] = useState(false);
  const notice = status?.notice;
  if (!notice?.pending) return null;
  const confirm = async () => {
    setBusy(true);
    try {
      await workApi.consent(notice.version);
      await reload();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      open
      closable={false}
      maskClosable={false}
      keyboard={false}
      title={t("mindpool.records.noticeTitle")}
      footer={
        <Button type="primary" loading={busy} onClick={() => void confirm()}>
          {t("mindpool.records.noticeConfirm")}
        </Button>
      }
    >
      <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{notice.text}</Typography.Paragraph>
      <Typography.Paragraph type="secondary">{t("mindpool.records.noticeAfter")}</Typography.Paragraph>
    </Modal>
  );
}

export default function NoticeGate() {
  return cachedRole() === "work" ? <Gate /> : null;
}
