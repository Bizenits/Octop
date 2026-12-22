/** A searchable list of work records with a detail drawer (admin, department manager or the employee). */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Drawer, Input, Select, Space, Table } from "antd";
import dayjs from "dayjs";
import {
  serverApi,
  type RecordQuery,
  type WorkRecord,
  type WorkRecordRow,
} from "../mindpool/api";
import RecordDetail from "./RecordDetail";
import "../i18n";

const PAGE = 50;

/** Whose records: my own, everyone's (admin), or my departments' (manager). */
export type RecordScope = "mine" | "admin" | "team";
const LIST = { mine: serverApi.myRecords, admin: serverApi.records, team: serverApi.teamRecords };
const OPEN = { mine: serverApi.myRecord, admin: serverApi.record, team: serverApi.teamRecord };

export default function RecordsView({
  scope,
  users = [],
}: {
  scope: RecordScope;
  users?: { id: number; label: string }[];
}) {
  const admin = scope !== "mine";
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [rows, setRows] = useState<WorkRecordRow[]>([]);
  const [q, setQ] = useState("");
  const [userId, setUserId] = useState<number | undefined>();
  const [page, setPage] = useState(0);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState<WorkRecord | null>(null);

  const load = useCallback(async () => {
    const query: RecordQuery = { q, limit: PAGE + 1, offset: page * PAGE };
    if (admin && userId) query.user_id = userId;
    setLoading(true);
    try {
      setRows(await LIST[scope](query));
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [admin, scope, message, page, q, userId]);

  useEffect(() => {
    void load();
  }, [load]);

  const show = async (id: string) => {
    try {
      setOpen(await OPEN[scope](id));
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Input.Search
          allowClear
          placeholder={t("mindpool.records.search")}
          style={{ width: 280 }}
          onSearch={(v) => {
            setPage(0);
            setQ(v.trim());
          }}
        />
        {admin ? (
          <Select
            allowClear
            showSearch
            optionFilterProp="label"
            placeholder={t("mindpool.records.allPeople")}
            style={{ width: 200 }}
            value={userId}
            onChange={(v) => {
              setPage(0);
              setUserId(v);
            }}
            options={users.map((u) => ({ value: u.id, label: u.label }))}
          />
        ) : null}
      </Space>
      <Table<WorkRecordRow>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={rows.slice(0, PAGE)}
        onRow={(r) => ({ onClick: () => void show(r.id), style: { cursor: "pointer" } })}
        pagination={{
          current: page + 1,
          pageSize: PAGE,
          total: page * PAGE + rows.length,
          onChange: (p) => setPage(p - 1),
          showSizeChanger: false,
        }}
        columns={[
          {
            title: t("mindpool.records.time"),
            dataIndex: "ts",
            width: 150,
            render: (v: number) => dayjs.unix(v).format("MM-DD HH:mm"),
          },
          ...(admin ? [{ title: t("mindpool.admin.user"), dataIndex: "user_label", width: 120 }] : []),
          {
            title: t("mindpool.records.project"),
            key: "project",
            width: 140,
            render: (_: unknown, r: WorkRecordRow) => r.project_name || r.project_alias || "—",
          },
          {
            title: t("mindpool.records.what"),
            key: "what",
            render: (_: unknown, r: WorkRecordRow) => r.title || r.question || t("mindpool.records.metadataOnly"),
            ellipsis: true,
          },
          { title: t("mindpool.records.filesCol"), dataIndex: "file_count", width: 70 },
          {
            title: t("mindpool.admin.tokens"),
            dataIndex: "tokens",
            width: 100,
            render: (v: number) => v.toLocaleString(),
          },
        ]}
      />
      <Drawer
        open={!!open}
        width={720}
        title={open?.title || t("mindpool.records.detail")}
        onClose={() => setOpen(null)}
      >
        {open ? <RecordDetail rec={open} /> : null}
      </Drawer>
    </>
  );
}
