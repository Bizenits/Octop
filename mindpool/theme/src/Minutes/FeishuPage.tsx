/** Company server: connect my own Feishu account, so work mode can bring in my Feishu Minutes. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Button, Popconfirm, Space, Typography } from "antd";
import dayjs from "dayjs";
import PageShell from "@/layouts/PageShell";
import { minutesApi, type FeishuStatus } from "./api";
import "../i18n";

export default function FeishuPage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [status, setStatus] = useState<FeishuStatus | null>(null);
  const params = new URLSearchParams(window.location.search);
  const error = params.get("error");
  const justConnected = params.get("connected") === "1";

  const load = useCallback(async () => {
    try {
      setStatus(await minutesApi.status());
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const connect = async () => {
    try {
      window.location.href = (await minutesApi.authorize()).url;
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };
  const disconnect = async () => {
    try {
      await minutesApi.disconnect();
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <PageShell title={t("mindpool.minutes.title")} subtitle={t("mindpool.minutes.subtitle")}>
      <div style={{ maxWidth: 640 }}>
        {error ? <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} /> : null}
        {justConnected && status?.connected ? (
          <Alert type="success" showIcon message={t("mindpool.minutes.connectedNow")} style={{ marginBottom: 12 }} />
        ) : null}
        {status && !status.app_ready ? (
          <Alert type="info" showIcon message={t("mindpool.minutes.noApp")} />
        ) : null}
        {status?.app_ready ? (
          <>
            <Typography.Paragraph>
              {status.connected
                ? t("mindpool.minutes.connectedAs", {
                    name: status.name || t("mindpool.minutes.yourAccount"),
                    time: dayjs.unix(status.connected_at).format("YYYY-MM-DD"),
                  })
                : t("mindpool.minutes.notConnected")}
            </Typography.Paragraph>
            {status.expired ? (
              <Alert type="warning" showIcon message={t("mindpool.minutes.expired")} style={{ marginBottom: 12 }} />
            ) : null}
            <Space>
              <Button type="primary" onClick={() => void connect()}>
                {status.connected ? t("mindpool.minutes.reconnect") : t("mindpool.minutes.connect")}
              </Button>
              {status.connected ? (
                <Popconfirm title={t("mindpool.minutes.disconnectConfirm")} onConfirm={() => void disconnect()}>
                  <Button>{t("mindpool.minutes.disconnect")}</Button>
                </Popconfirm>
              ) : null}
            </Space>
            <Typography.Paragraph type="secondary" style={{ marginTop: 16 }}>
              {t("mindpool.minutes.how")}
            </Typography.Paragraph>
          </>
        ) : null}
      </div>
    </PageShell>
  );
}
