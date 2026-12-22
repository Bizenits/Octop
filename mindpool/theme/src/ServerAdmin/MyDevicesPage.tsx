/** Company server: the signed-in employee's own computers. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Popconfirm, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import AccessLog from "../Knowledge/AccessLog";
import MyDlpPanel from "../Compliance/MyDlpPanel";
import MyAppsPanel from "../Knowledge/MyAppsPanel";
import PageShell from "@/layouts/PageShell";
import { serverApi, type Device } from "../mindpool/api";
import "../i18n";

const ts = (v: number) => (v ? dayjs.unix(v).format("YYYY-MM-DD HH:mm") : "—");

export default function MyDevicesPage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [devices, setDevices] = useState<Device[] | null>(null);

  const load = useCallback(async () => {
    try {
      setDevices(await serverApi.myDevices());
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const revoke = async (id: string) => {
    try {
      await serverApi.revokeMine(id);
      message.success(t("mindpool.devices.revoked"));
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <PageShell title={t("mindpool.devices.title")} subtitle={t("mindpool.devices.subtitle")}>
      <Table<Device>
        rowKey="device_id"
        size="small"
        loading={!devices}
        dataSource={devices ?? []}
        pagination={{ pageSize: 20 }}
        locale={{ emptyText: t("mindpool.devices.none") }}
        columns={[
          { title: t("mindpool.enroll.computer"), dataIndex: "name" },
          {
            title: t("mindpool.admin.mode"),
            dataIndex: "mode",
            render: (v?: string) => t(`mindpool.mode.navLabel.${v || "work"}`),
          },
          { title: t("mindpool.enroll.system"), dataIndex: "os" },
          { title: t("mindpool.enroll.version"), dataIndex: "client_version" },
          {
            title: t("mindpool.admin.state"),
            dataIndex: "status",
            render: (s: string) => (
              <Tag color={s === "active" ? "green" : "red"}>
                {t(`mindpool.admin.deviceState.${s}`, { defaultValue: s })}
              </Tag>
            ),
          },
          { title: t("mindpool.devices.created"), dataIndex: "created_at", render: ts },
          { title: t("mindpool.admin.lastSeen"), dataIndex: "last_seen_at", render: ts },
          {
            title: "",
            key: "act",
            render: (_: unknown, d: Device) =>
              d.status === "active" ? (
                <Popconfirm title={t("mindpool.devices.revokeConfirm")} onConfirm={() => void revoke(d.device_id)}>
                  <Button size="small" danger>
                    {t("mindpool.admin.revoke")}
                  </Button>
                </Popconfirm>
              ) : null,
          },
        ]}
      />
      <MyDlpPanel />
      <MyAppsPanel />
      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.minutes.title")}
      </Typography.Title>
      <Typography.Paragraph type="secondary">
        {t("mindpool.minutes.subtitle")} <a href="/mindpool/feishu">{t("mindpool.minutes.connect")}</a>
      </Typography.Paragraph>
      <AccessLog scope="me" />
    </PageShell>
  );
}
