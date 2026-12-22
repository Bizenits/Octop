/** Work-mode project: bring a Feishu minute's transcript into the folder as a Markdown file. */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Button, Input, Modal, Typography } from "antd";
import { minutesApi, type MinuteImport } from "./api";
import "../i18n";

export default function ImportMinute({ projectId, onDone }: { projectId: string; onDone: (path: string) => void }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [link, setLink] = useState("");
  const [busy, setBusy] = useState(false);
  const [need, setNeed] = useState<Extract<MinuteImport, { connected: false }> | null>(null);

  const go = async () => {
    setBusy(true);
    try {
      const got = await minutesApi.importMinute(projectId, link.trim());
      if (got.connected) {
        message.success(t("mindpool.minutes.imported", { path: got.path }));
        setOpen(false);
        setLink("");
        setNeed(null);
        onDone(got.path);
      } else {
        setNeed(got);
      }
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Button size="small" onClick={() => setOpen(true)}>
        {t("mindpool.minutes.import")}
      </Button>
      <Modal
        open={open}
        title={t("mindpool.minutes.import")}
        okText={t("mindpool.minutes.importOk")}
        okButtonProps={{ disabled: !link.trim(), loading: busy }}
        onOk={() => void go()}
        onCancel={() => setOpen(false)}
      >
        <Typography.Paragraph type="secondary">{t("mindpool.minutes.importHint")}</Typography.Paragraph>
        <Input
          placeholder="https://xxx.feishu.cn/minutes/obcn…"
          value={link}
          onChange={(e) => setLink(e.target.value)}
          onPressEnter={() => link.trim() && void go()}
        />
        {need ? (
          <Alert
            style={{ marginTop: 12 }}
            type="warning"
            showIcon
            message={need.message}
            description={
              <a href={need.connect_url} target="_blank" rel="noreferrer">
                {t("mindpool.minutes.openConnect")}
              </a>
            }
          />
        ) : null}
      </Modal>
    </>
  );
}
