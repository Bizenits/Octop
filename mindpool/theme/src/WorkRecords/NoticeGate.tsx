/**
 * Before the company's models can be used, the employee reads what the
 * company records and confirms it. Shown over every page while a confirmation
 * is due. In personal mode it can be put off: the employee's own models keep
 * working and nothing is reported until they confirm.
 */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Modal, Typography } from "antd";
import { workApi } from "../mindpool/api";
import { cachedRole } from "../mindpool/role";
import { useWorkStatus } from "../WorkMode/useWorkStatus";
import "../i18n";

function Gate({ personal }: { personal: boolean }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const { status, reload } = useWorkStatus();
  const [busy, setBusy] = useState(false);
  const [later, setLater] = useState(false);
  const notice = status?.notice;
  if (!notice?.pending || later) return null;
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
      title={t(personal ? "mindpool.personal.noticeTitle" : "mindpool.records.noticeTitle")}
      footer={
        <>
          {personal ? (
            <Button onClick={() => setLater(true)}>{t("mindpool.personal.noticeLater")}</Button>
          ) : null}
          <Button type="primary" loading={busy} onClick={() => void confirm()}>
            {t("mindpool.records.noticeConfirm")}
          </Button>
        </>
      }
    >
      <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{notice.text}</Typography.Paragraph>
      <Typography.Paragraph type="secondary">
        {t(personal ? "mindpool.personal.noticeAfter" : "mindpool.records.noticeAfter")}
      </Typography.Paragraph>
    </Modal>
  );
}

export default function NoticeGate() {
  const role = cachedRole();
  return role === "work" || role === "personal" ? <Gate personal={role === "personal"} /> : null;
}
