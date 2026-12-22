/** Company server admin: quota alerts and the chat robots they go to. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, InputNumber, Button, Input, Select, Space, Switch, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { serverApi, type QuotaAlert, type RobotKind } from "../mindpool/api";
import "../i18n";

interface RobotDraft {
  /** Empty until saved. */
  id: string;
  key: string;
  kind: RobotKind;
  name: string;
  url: string;
  secret: string;
  url_hint: string;
  has_secret: boolean;
}

const text = (err: unknown) => (err instanceof Error ? err.message : String(err));

export default function AlertsTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [alerts, setAlerts] = useState<QuotaAlert[]>([]);
  const [robots, setRobots] = useState<RobotDraft[]>([]);
  const [personal, setPersonal] = useState(false);
  const [failure, setFailure] = useState({ percent: 20, minCalls: 20 });

  const load = useCallback(async () => {
    try {
      const v = await serverApi.alerts();
      setAlerts(v.alerts);
      setPersonal(v.settings.send_personal);
      setFailure({ percent: v.settings.failure_percent ?? 20, minCalls: v.settings.failure_min_calls ?? 20 });
      setRobots(v.settings.robots.map((r) => ({ ...r, key: r.id, url: "", secret: "" })));
    } catch (err) {
      message.error(text(err));
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const edit = (key: string, patch: Partial<RobotDraft>) =>
    setRobots((list) => list.map((r) => (r.key === key ? { ...r, ...patch } : r)));

  const save = async () => {
    try {
      await serverApi.saveAlerts({
        send_personal: personal,
        failure_percent: failure.percent,
        failure_min_calls: failure.minCalls,
        robots: robots.map(({ id, kind, name, url, secret }) => ({ id, kind, name, url, secret })),
      });
      message.success(t("mindpool.alerts.saved"));
      await load();
    } catch (err) {
      message.error(text(err));
    }
  };

  const test = async (id: string) => {
    try {
      const r = await serverApi.testRobot(id);
      if (r.ok) message.success(t("mindpool.alerts.testOk"));
      else message.error(r.error);
    } catch (err) {
      message.error(text(err));
    }
  };

  return (
    <>
      <Typography.Paragraph type="secondary">{t("mindpool.alerts.explain")}</Typography.Paragraph>
      <Typography.Title level={5}>{t("mindpool.alerts.robots")}</Typography.Title>
      <Space direction="vertical" style={{ width: "100%" }}>
        {robots.map((r) => (
          <Space key={r.key} wrap>
            <Select
              style={{ width: 120 }}
              value={r.kind}
              disabled={!!r.id}
              onChange={(kind: RobotKind) => edit(r.key, { kind })}
              options={(["feishu", "wecom", "dingtalk"] as const).map((k) => ({
                value: k,
                label: t(`mindpool.alerts.kind.${k}`),
              }))}
            />
            <Input
              style={{ width: 140 }}
              placeholder={t("mindpool.alerts.robotName")}
              value={r.name}
              onChange={(e) => edit(r.key, { name: e.target.value })}
            />
            <Input
              style={{ width: 360 }}
              placeholder={
                r.id ? t("mindpool.alerts.urlKeep", { hint: r.url_hint }) : t("mindpool.alerts.url")
              }
              value={r.url}
              onChange={(e) => edit(r.key, { url: e.target.value })}
            />
            {r.kind === "wecom" ? null : (
              <Input.Password
                style={{ width: 200 }}
                autoComplete="new-password"
                placeholder={t(r.has_secret ? "mindpool.alerts.secretKeep" : "mindpool.alerts.secret")}
                value={r.secret}
                onChange={(e) => edit(r.key, { secret: e.target.value })}
              />
            )}
            <Button disabled={!r.id} onClick={() => void test(r.id)}>
              {t("mindpool.alerts.test")}
            </Button>
            <Button type="link" danger onClick={() => setRobots((l) => l.filter((x) => x.key !== r.key))}>
              {t("mindpool.alerts.remove")}
            </Button>
          </Space>
        ))}
        <Button
          onClick={() =>
            setRobots((l) => [
              ...l,
              { id: "", key: `new-${Date.now()}`, kind: "feishu", name: "", url: "", secret: "", url_hint: "", has_secret: false },
            ])
          }
        >
          {t("mindpool.alerts.add")}
        </Button>
        <Space>
          <Switch checked={personal} onChange={setPersonal} aria-label={t("mindpool.alerts.sendPersonal")} />
          {t("mindpool.alerts.sendPersonal")}
          <Typography.Text type="secondary">{t("mindpool.alerts.sendPersonalHint")}</Typography.Text>
        </Space>
        <Space wrap>
          {t("mindpool.alerts.failureLine")}
          <InputNumber
            min={0}
            max={100}
            addonAfter="%"
            style={{ width: 120 }}
            value={failure.percent}
            onChange={(v) => setFailure({ ...failure, percent: v ?? 0 })}
          />
          {t("mindpool.alerts.failureMin")}
          <InputNumber
            min={1}
            max={100000}
            style={{ width: 120 }}
            value={failure.minCalls}
            onChange={(v) => setFailure({ ...failure, minCalls: v ?? 20 })}
          />
          <Typography.Text type="secondary">{t("mindpool.alerts.failureHint")}</Typography.Text>
        </Space>
        <Button type="primary" onClick={() => void save()}>
          {t("mindpool.alerts.save")}
        </Button>
      </Space>
      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.alerts.history")}
      </Typography.Title>
      <Table<QuotaAlert>
        rowKey="id"
        size="small"
        dataSource={alerts}
        locale={{ emptyText: t("mindpool.alerts.none") }}
        pagination={{ pageSize: 20 }}
        columns={[
          { title: t("mindpool.records.time"), dataIndex: "ts", render: (v: number) => dayjs.unix(v).format("MM-DD HH:mm") },
          { title: t("mindpool.alerts.who"), dataIndex: "label" },
          { title: "", dataIndex: "scope", render: (v: string) => t(`mindpool.alerts.scope.${v}`) },
          { title: t("mindpool.alerts.period"), dataIndex: "period" },
          {
            title: t("mindpool.alerts.level"),
            key: "level",
            render: (_: unknown, a: QuotaAlert) =>
              a.scope === "system" || a.scope === "catalog" ? (
                "—"
              ) : (
              <>
                <Tag color={a.threshold >= 100 ? "red" : "orange"}>{a.threshold}%</Tag>
                {a.used.toLocaleString()} / {a.quota.toLocaleString()}
              </>
            ),
          },
          {
            title: t("mindpool.alerts.delivery"),
            dataIndex: "delivery",
            render: (v: string) => v || t("mindpool.alerts.notSent"),
          },
        ]}
      />
    </>
  );
}
