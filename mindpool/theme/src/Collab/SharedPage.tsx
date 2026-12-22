/** Company server: an archive opened by its read-only link (sign-in required). */
import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Alert, Space, Tag, Typography } from "antd";
import dayjs from "dayjs";
import PageShell from "@/layouts/PageShell";
import { ArchiveFiles } from "./ArchivesPage";
import { collabApi, type Archive } from "./api";
import "../i18n";

export default function SharedPage() {
  const { t } = useTranslation();
  const { token = "" } = useParams();
  const [archive, setArchive] = useState<Archive | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    collabApi
      .shared(token)
      .then(setArchive)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [token]);
  return (
    <PageShell title={archive?.title ?? t("mindpool.collab.sharedTitle")} subtitle={t("mindpool.collab.sharedSubtitle")}>
      {error ? <Alert type="warning" showIcon message={error} /> : null}
      {archive ? (
        <Space direction="vertical" style={{ width: "100%" }}>
          <Space wrap>
            <Tag>{archive.user_label}</Tag>
            {archive.project_name ? <Tag>{archive.project_name}</Tag> : null}
            <Typography.Text type="secondary">{dayjs.unix(archive.ts).format("YYYY-MM-DD HH:mm")}</Typography.Text>
          </Space>
          {archive.note ? <Typography.Paragraph>{archive.note}</Typography.Paragraph> : null}
          <ArchiveFiles archive={archive} fetchFile={(n) => collabApi.sharedFile(token, n)} />
          {archive.owner ? null : (
            <Typography.Text type="secondary">{t("mindpool.collab.viewLogged")}</Typography.Text>
          )}
        </Space>
      ) : null}
    </PageShell>
  );
}
