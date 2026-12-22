/** Work mode: send chosen result files to the company server (batch 15). */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Checkbox, Input, Modal, Space, Typography } from "antd";
import { collabApi } from "./api";
import "../i18n";

export default function ArchiveButton({
  projectId,
  projectName,
  paths,
  onDone,
}: {
  projectId: string;
  projectName: string;
  paths: string[];
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [note, setNote] = useState("");
  const [team, setTeam] = useState(false);
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    try {
      const got = await collabApi.archive(projectId, { paths, title: title || projectName, note, team });
      message.success(t("mindpool.collab.archived", { n: got.files }));
      setOpen(false);
      setNote("");
      onDone();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Button size="small" disabled={!paths.length} onClick={() => setOpen(true)}>
        {t("mindpool.collab.archive", { n: paths.length })}
      </Button>
      <Modal
        open={open}
        title={t("mindpool.collab.archiveTitle")}
        okText={t("mindpool.collab.archiveOk")}
        confirmLoading={busy}
        onOk={() => void submit()}
        onCancel={() => setOpen(false)}
      >
        <Space direction="vertical" style={{ width: "100%" }}>
          <Typography.Paragraph type="secondary">{t("mindpool.collab.archiveExplain")}</Typography.Paragraph>
          <Typography.Text>{paths.join("、")}</Typography.Text>
          <Input value={title} placeholder={projectName} onChange={(e) => setTitle(e.target.value)} />
          <Input.TextArea rows={2} value={note} placeholder={t("mindpool.collab.notePlaceholder")} onChange={(e) => setNote(e.target.value)} />
          <Checkbox checked={team} onChange={(e) => setTeam(e.target.checked)}>
            {t("mindpool.collab.toTeam")}
          </Checkbox>
        </Space>
      </Modal>
    </>
  );
}
