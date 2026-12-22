/** Server instances, background-job leases and model channels, under system health. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import dayjs from "dayjs";
import { Table, Tag, Typography } from "antd";
import { reliabilityApi, type ClusterView } from "./api";
import "../i18n";

const ts = (v: number) => (v ? dayjs.unix(v).format("MM-DD HH:mm:ss") : "—");

export default function ClusterPanel() {
  const { t } = useTranslation();
  const [view, setView] = useState<ClusterView | null>(null);

  const load = useCallback(async () => {
    try {
      setView(await reliabilityApi.cluster());
    } catch {
      setView(null);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (!view) return null;
  const leaseName = (n: string) => t(`mindpool.reliability.leaseNames.${n}`, { defaultValue: n });
  const hostOf = new Map(view.instances.map((i) => [i.id, i.host]));

  return (
    <>
      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.reliability.clusterTitle")}
      </Typography.Title>
      <Typography.Paragraph type="secondary">{t("mindpool.reliability.clusterHint")}</Typography.Paragraph>
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        style={{ maxWidth: 820 }}
        dataSource={view.instances}
        columns={[
          {
            title: t("mindpool.reliability.instance"),
            dataIndex: "id",
            render: (id: string, r) => (
              <>
                <Typography.Text code>{id.slice(0, 12)}</Typography.Text>
                {r.me ? <Tag color="blue">{t("mindpool.reliability.thisOne")}</Tag> : null}
              </>
            ),
          },
          { title: t("mindpool.reliability.host"), dataIndex: "host" },
          { title: t("mindpool.reliability.version"), dataIndex: "version" },
          { title: t("mindpool.reliability.started"), dataIndex: "started_at", render: ts },
          { title: t("mindpool.reliability.seen"), dataIndex: "seen_at", render: ts },
          {
            title: t("mindpool.reliability.channelState"),
            dataIndex: "alive",
            render: (a: boolean) =>
              a ? <Tag color="green">{t("mindpool.reliability.alive")}</Tag> : <Tag>{t("mindpool.reliability.offline")}</Tag>,
          },
        ]}
      />
      <Typography.Title level={5} style={{ marginTop: 16 }}>
        {t("mindpool.reliability.leases")}
      </Typography.Title>
      <Table
        rowKey="name"
        size="small"
        pagination={false}
        style={{ maxWidth: 820 }}
        dataSource={view.leases.filter((l) => l.active)}
        columns={[
          { title: t("mindpool.reliability.lease"), dataIndex: "name", render: leaseName },
          {
            title: t("mindpool.reliability.holder"),
            dataIndex: "holder",
            render: (h: string, r) => (
              <>
                {hostOf.get(h) ?? h.slice(0, 12)}
                {r.mine ? <Tag color="blue">{t("mindpool.reliability.thisOne")}</Tag> : null}
              </>
            ),
          },
          { title: t("mindpool.reliability.expires"), dataIndex: "expires_at", render: ts },
        ]}
      />
      <Typography.Title level={5} style={{ marginTop: 16 }}>
        {t("mindpool.reliability.channels")}
      </Typography.Title>
      <Typography.Paragraph type="secondary">{t("mindpool.reliability.channelsHint")}</Typography.Paragraph>
      <Table
        rowKey="provider"
        size="small"
        pagination={false}
        style={{ maxWidth: 820 }}
        dataSource={view.channels}
        locale={{ emptyText: t("mindpool.reliability.noChannels") }}
        columns={[
          { title: t("mindpool.reliability.provider"), dataIndex: "provider" },
          {
            title: t("mindpool.reliability.channelState"),
            dataIndex: "open",
            render: (open: boolean, r) =>
              open ? (
                <Tag color="red">{t("mindpool.reliability.paused", { n: r.seconds_left })}</Tag>
              ) : (
                <Tag color="green">{t("mindpool.reliability.working")}</Tag>
              ),
          },
          { title: t("mindpool.reliability.failures"), dataIndex: "failures" },
          { title: t("mindpool.reliability.tripped"), dataIndex: "tripped" },
          {
            title: t("mindpool.reliability.lastErrorCol"),
            dataIndex: "last_error",
            render: (e: string) => <Typography.Text type="secondary">{e ? e.slice(0, 120) : "—"}</Typography.Text>,
          },
        ]}
      />
    </>
  );
}
