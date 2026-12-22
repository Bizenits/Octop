/** Company server: the AI apps an employee connected to company knowledge. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Popconfirm, Table, Typography } from "antd";
import dayjs from "dayjs";
import { serverApi, type ConnectedApps } from "../mindpool/api";
import "../i18n";

const ts = (v: number) => (v ? dayjs.unix(v).format("YYYY-MM-DD HH:mm") : "—");

export default function MyAppsPanel() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<ConnectedApps | null>(null);

  const load = useCallback(async () => {
    try {
      setView(await serverApi.myApps());
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  // Nothing to show while the company keeps this closed.
  if (!view || (!view.mcp_url && view.apps.length === 0)) return null;
  const revoke = async (id: string) => {
    try {
      await serverApi.revokeApp(id);
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };
  return (
    <>
      <Typography.Title level={5} style={{ marginTop: 32 }}>
        {t("mindpool.knowledge.apps")}
      </Typography.Title>
      {view.mcp_url ? (
        <Typography.Paragraph type="secondary">
          {t("mindpool.knowledge.appsHint")}{" "}
          <Typography.Text code copyable>
            {view.mcp_url}
          </Typography.Text>
        </Typography.Paragraph>
      ) : null}
      <Table
        rowKey="id"
        size="small"
        dataSource={view.apps}
        pagination={{ pageSize: 20 }}
        locale={{ emptyText: t("mindpool.knowledge.appsNone") }}
        columns={[
          { title: t("mindpool.knowledge.app"), dataIndex: "name" },
          { title: t("mindpool.knowledge.connected"), dataIndex: "created_at", render: ts },
          { title: t("mindpool.knowledge.lastUsed"), dataIndex: "last_used_at", render: ts },
          {
            title: "",
            key: "act",
            width: 120,
            render: (_: unknown, a: { id: string }) => (
              <Popconfirm title={t("mindpool.knowledge.disconnectConfirm")} onConfirm={() => void revoke(a.id)}>
                <Button size="small" danger>
                  {t("mindpool.knowledge.disconnect")}
                </Button>
              </Popconfirm>
            ),
          },
        ]}
      />
    </>
  );
}
