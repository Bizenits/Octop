/** Company server admin: how the company uses Mindpool, and the batch 14 settings. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Card, Col, Empty, InputNumber, Row, Select, Space, Statistic, Switch, Table, Typography } from "antd";
import { opsApi, type OpsOverview, type OpsSettings } from "./api";
import "../i18n";

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));

export function OpsSettingsCard({ only }: { only?: (keyof OpsSettings)[] }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [s, setS] = useState<OpsSettings | null>(null);
  useEffect(() => {
    opsApi.settings().then(setS).catch(() => setS(null));
  }, []);
  if (!s) return null;
  const save = async (next: OpsSettings) => {
    setS(next);
    try {
      setS(await opsApi.saveSettings(next));
      message.success(t("mindpool.ops.saved"));
    } catch (err) {
      message.error(errorText(err));
    }
  };
  const show = (k: keyof OpsSettings) => !only || only.includes(k);
  const toggle = (k: "feedback_enabled" | "submissions_enabled" | "require_eval") =>
    show(k) ? (
      <Space key={k}>
        <Switch size="small" checked={s[k]} onChange={(v) => void save({ ...s, [k]: v })} />
        {t(`mindpool.ops.${k === "feedback_enabled" ? "feedbackEnabled" : k === "submissions_enabled" ? "submissionsEnabled" : "requireEval"}`)}
      </Space>
    ) : null;
  return (
    <Space direction="vertical">
      {toggle("feedback_enabled")}
      {toggle("submissions_enabled")}
      {toggle("require_eval")}
      {show("pass_percent") && s.require_eval ? (
        <Space>
          {t("mindpool.ops.passPercent")}
          <InputNumber
            size="small"
            min={1}
            max={100}
            value={s.pass_percent}
            onChange={(v) => typeof v === "number" && void save({ ...s, pass_percent: v })}
          />
        </Space>
      ) : null}
    </Space>
  );
}

export default function OverviewTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [days, setDays] = useState(30);
  const [o, setO] = useState<OpsOverview | null>(null);
  const load = useCallback(async () => {
    try {
      setO(await opsApi.overview(days));
    } catch (err) {
      message.error(errorText(err));
    }
  }, [days, message]);
  useEffect(() => {
    void load();
  }, [load]);
  if (!o) return null;
  const maxTokens = Math.max(1, ...o.days.map((d) => d.tokens));
  const stat = (title: string, value: number) => (
    <Col xs={12} md={6} key={title}>
      <Card size="small">
        <Statistic title={title} value={value} />
      </Card>
    </Col>
  );
  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <Space>
        {t("mindpool.ops.days")}
        <Select
          size="small"
          value={days}
          onChange={setDays}
          options={[7, 30, 90].map((n) => ({ value: n, label: t("mindpool.ops.daysN", { n }) }))}
        />
      </Space>
      <Row gutter={[12, 12]}>
        {stat(t("mindpool.ops.enrolled"), o.enrolled_people)}
        {stat(t("mindpool.ops.activeToday"), o.active_today)}
        {stat(t("mindpool.ops.activeWeek"), o.active_week)}
        {stat(t("mindpool.ops.turns"), o.turns)}
        {stat(t("mindpool.ops.tokens"), o.tokens)}
        {stat(t("mindpool.ops.cited"), o.cited_turns)}
        {stat(t("mindpool.ops.adopted"), o.knowledge_adopted)}
        {stat(t("mindpool.ops.feedbackUp"), o.feedback.up)}
        {stat(t("mindpool.ops.feedbackDown"), o.feedback.down)}
        {stat(t("mindpool.ops.feedbackOpen"), o.feedback.open)}
        {stat(t("mindpool.ops.catalogItems"), o.catalog.items)}
        {stat(t("mindpool.ops.catalogPilot"), o.catalog.pilot)}
        {stat(t("mindpool.ops.submissionsPending"), o.submissions_pending)}
      </Row>
      <Card size="small" title={t("mindpool.ops.byDay")}>
        <Table
          size="small"
          rowKey="day"
          pagination={false}
          scroll={{ y: 320 }}
          dataSource={[...o.days].reverse()}
          columns={[
            { title: t("mindpool.ops.day"), dataIndex: "day", width: 110 },
            { title: t("mindpool.ops.people"), dataIndex: "people", width: 70 },
            { title: t("mindpool.ops.calls"), dataIndex: "calls", width: 70 },
            { title: t("mindpool.ops.turns"), dataIndex: "turns", width: 90 },
            { title: t("mindpool.ops.cited"), dataIndex: "cited", width: 130 },
            {
              title: t("mindpool.ops.tokens"),
              dataIndex: "tokens",
              render: (v: number) => (
                <Space>
                  <div
                    style={{
                      width: `${Math.round((v * 160) / maxTokens)}px`,
                      height: 8,
                      background: "var(--ant-color-primary, #1677ff)",
                      borderRadius: 4,
                    }}
                  />
                  {v.toLocaleString()}
                </Space>
              ),
            },
          ]}
        />
      </Card>
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={12}>
          <Card size="small" title={t("mindpool.ops.byDept")}>
            <Table
              size="small"
              rowKey="group_id"
              pagination={false}
              dataSource={o.departments}
              columns={[
                {
                  title: t("mindpool.ops.dept"),
                  key: "n",
                  render: (_: unknown, d: OpsOverview["departments"][number]) => d.name || t("mindpool.ops.noDept"),
                },
                { title: t("mindpool.ops.people"), dataIndex: "people", width: 70 },
                { title: t("mindpool.ops.calls"), dataIndex: "calls", width: 80 },
                { title: t("mindpool.ops.tokens"), dataIndex: "tokens", render: (v: number) => v.toLocaleString() },
              ]}
            />
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card size="small" title={t("mindpool.ops.topCited")}>
            {o.top_cited.length ? (
              <Table
                size="small"
                rowKey="title"
                pagination={false}
                dataSource={o.top_cited}
                columns={[
                  { title: "", dataIndex: "title" },
                  { title: "", dataIndex: "count", width: 60 },
                ]}
              />
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("mindpool.ops.noCited")} />
            )}
          </Card>
        </Col>
      </Row>
      <Card size="small" title={t("mindpool.ops.settings")}>
        <OpsSettingsCard />
      </Card>
      <Typography.Text type="secondary" />
    </Space>
  );
}
