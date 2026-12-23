/** Work computer: let me follow this computer's running conversations on the company web page. */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Card, Space, Switch, Typography } from "antd";
import dayjs from "dayjs";
import { liveApi, type ClientLive } from "./api";
import "../i18n";

export default function ShareSwitch({
  live,
  serverUrl,
  onChange,
}: {
  live?: ClientLive;
  serverUrl: string;
  onChange: () => void;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  if (!live || (!live.allowed && !live.enabled)) return null;

  const toggle = async (on: boolean) => {
    setBusy(true);
    try {
      await liveApi.setSharing(on);
      onChange();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card size="small" title={t("mindpool.live.shareTitle")} data-testid="mindpool-live-share">
      <Space direction="vertical">
        <Space>
          <Switch checked={live.enabled} loading={busy} onChange={(v) => void toggle(v)} />
          <span>{t("mindpool.live.shareLabel")}</span>
        </Space>
        <Typography.Text type="secondary">{t("mindpool.live.shareHint")}</Typography.Text>
        {live.enabled ? (
          <Typography.Text type="secondary">
            {t("mindpool.live.shareWhere")}{" "}
            <Typography.Link href={`${serverUrl}/mindpool/live`} target="_blank">
              {`${serverUrl}/mindpool/live`}
            </Typography.Link>
            {live.last_push_at ? ` · ${t("mindpool.live.lastPush", { time: dayjs.unix(live.last_push_at).format("HH:mm:ss") })}` : ""}
          </Typography.Text>
        ) : null}
        {live.enabled && !live.allowed ? (
          <Typography.Text type="warning">{t("mindpool.live.paused")}</Typography.Text>
        ) : null}
        {live.last_error ? <Typography.Text type="danger">{live.last_error}</Typography.Text> : null}
      </Space>
    </Card>
  );
}
