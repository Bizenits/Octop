/** System admin and auditor: what needs attention, and which client versions are out there. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Button, Card, Col, List, Row, Statistic, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { orgApi, type Health } from "./api";
import ClusterPanel from "../Reliability/ClusterPanel";
import "../i18n";

const LEVEL = { ok: "success", warn: "warning", error: "error" } as const;
const TAG = { ok: "green", warn: "gold", error: "red" } as const;

export default function HealthTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [h, setH] = useState<Health | null>(null);
  const load = useCallback(async () => {
    try {
      setH(await orgApi.health());
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  }, [message]);
  useEffect(() => {
    void load();
  }, [load]);
  if (!h) return null;
  const v = h.versions;
  return (
    <>
      <Alert
        type={LEVEL[h.level]}
        showIcon
        message={t(`mindpool.health.overall.${h.level}`)}
        action={<Button size="small" onClick={() => void load()}>{t("mindpool.health.refresh")}</Button>}
        description={t("mindpool.health.checkedAt", { time: dayjs.unix(h.checked_at).format("HH:mm:ss") })}
      />
      <List
        style={{ marginTop: 12, maxWidth: 900 }}
        size="small"
        bordered
        dataSource={h.checks}
        renderItem={(c) => (
          <List.Item>
            <Tag color={TAG[c.level]}>{t(`mindpool.health.level.${c.level}`)}</Tag>
            {c.text}
          </List.Item>
        )}
      />
      <Row gutter={12} style={{ marginTop: 16 }}>
        <Col span={6}>
          <Card size="small">
            <Statistic title={t("mindpool.health.calls")} value={h.gateway.calls} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title={t("mindpool.health.failed")} value={h.gateway.failed} suffix={`(${(h.gateway.failure_rate * 100).toFixed(1)}%)`} />
            {h.gateway.failovers ? (
              <Typography.Text type="secondary">
                {t("mindpool.reliability.failovers")}：{h.gateway.failovers}
              </Typography.Text>
            ) : null}
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title={t("mindpool.health.latency")} value={`${h.gateway.p50_ms} / ${h.gateway.p95_ms}`} suffix="ms" />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic
              title={t("mindpool.health.database", { kind: h.database.dialect })}
              value={h.database.size_mb ?? "—"}
              suffix={h.database.size_mb !== undefined ? "MB" : undefined}
            />
            {h.database.disk_free_gb !== undefined ? (
              <Typography.Text type="secondary">
                {t("mindpool.health.disk", { gb: h.database.disk_free_gb, percent: h.database.disk_free_percent })}
              </Typography.Text>
            ) : null}
          </Card>
        </Col>
      </Row>
      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.health.versions")}
      </Typography.Title>
      <Typography.Paragraph type="secondary">
        {t("mindpool.health.versionsSummary", {
          seen: v.seen,
          notSeen: v.not_seen,
          latest: v.latest || "—",
          older: v.older_than_latest,
          server: v.server_version,
        })}
      </Typography.Paragraph>
      <Table
        rowKey={(r) => `${r.version}-${r.mode}`}
        size="small"
        style={{ maxWidth: 700 }}
        dataSource={v.rows}
        pagination={false}
        locale={{ emptyText: t("mindpool.health.noDevices") }}
        columns={[
          {
            title: t("mindpool.health.version"),
            dataIndex: "version",
            render: (val: string, r) => (
              <>
                {val} {r.latest ? <Tag color="green">{t("mindpool.health.latest")}</Tag> : null}
                {r.below_min ? <Tag color="red">{t("mindpool.health.belowMin")}</Tag> : null}
              </>
            ),
          },
          { title: t("mindpool.health.mode"), dataIndex: "mode", render: (m: string) => t(`mindpool.health.modes.${m}`) },
          { title: t("mindpool.health.count"), dataIndex: "count" },
        ]}
      />
    <ClusterPanel />
    </>
  );
}
