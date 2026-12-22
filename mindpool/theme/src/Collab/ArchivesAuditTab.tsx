/** Auditor: every archived result; opening a file is logged. */
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Space, Table, Tag } from "antd";
import dayjs from "dayjs";
import { saveBlobAsFile } from "@/utils/saveBlobAsFile";
import { collabApi, type Archive } from "./api";
import "../i18n";

export default function ArchivesAuditTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [items, setItems] = useState<Archive[]>([]);
  useEffect(() => {
    collabApi
      .allArchives()
      .then((r) => setItems(r.items))
      .catch((err) => message.error(err instanceof Error ? err.message : String(err)));
  }, [message]);
  const open = async (a: Archive, n: number, name: string) => {
    try {
      await saveBlobAsFile(await collabApi.adminFile(a.id, n), name.split("/").pop() || "file");
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };
  return (
    <Table<Archive>
      size="small"
      rowKey="id"
      dataSource={items}
      expandable={{
        expandedRowRender: (a) => (
          <Space wrap>
            {a.files.map((f, n) => (
              <Button key={f.path} size="small" onClick={() => void open(a, n, f.path)}>
                {f.path}
              </Button>
            ))}
          </Space>
        ),
      }}
      columns={[
        { title: "", dataIndex: "ts", width: 120, render: (v: number) => dayjs.unix(v).format("YYYY-MM-DD HH:mm") },
        { title: t("mindpool.ops.who"), dataIndex: "user_label", width: 100, render: (v: string, a: Archive) => (a.source === "job" ? t("mindpool.collab.fromJob") : v) },
        { title: t("mindpool.collab.titleCol"), dataIndex: "title" },
        { title: t("mindpool.ops.project"), dataIndex: "project_name", width: 140 },
        { title: t("mindpool.collab.team"), key: "g", render: (_: unknown, a: Archive) => a.groups.map((g) => <Tag key={g}>{g}</Tag>) },
        { title: t("mindpool.ops.size"), dataIndex: "size", width: 90, render: (v: number) => `${Math.ceil(v / 1024)} KB` },
      ]}
    />
  );
}
