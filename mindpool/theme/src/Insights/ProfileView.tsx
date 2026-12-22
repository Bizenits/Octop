/** One person's work profile: volume, kinds of work, scores and the reasons behind them. */
import { useTranslation } from "react-i18next";
import { Card, Col, Descriptions, Empty, List, Row, Statistic, Tag, Typography } from "antd";
import dayjs from "dayjs";
import type { WorkProfile } from "../mindpool/api";
import "../i18n";

function Tags({ data }: { data: Record<string, number> }) {
  const entries = Object.entries(data);
  if (!entries.length) return <Typography.Text type="secondary">—</Typography.Text>;
  return (
    <>
      {entries.map(([k, v]) => (
        <Tag key={k} style={{ marginBottom: 4 }}>
          {k} × {v}
        </Tag>
      ))}
    </>
  );
}

export default function ProfileView({ p }: { p: WorkProfile }) {
  const { t } = useTranslation();
  if (!p.records) return <Empty description={t("mindpool.insight.noRecords")} />;
  const files = Object.entries(p.files)
    .map(([op, n]) => `${t(`mindpool.records.op.${op}`)} ${n}`)
    .join("，");
  return (
    <>
      <Row gutter={12} style={{ marginBottom: 16 }}>
        <Col span={6}>
          <Card size="small">
            <Statistic title={t("mindpool.insight.records")} value={p.records} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title={t("mindpool.insight.activeDays")} value={p.active_days} />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic
              title={t("mindpool.insight.avgScore")}
              value={p.avg_score ?? "—"}
              suffix={p.avg_score !== null ? "/ 5" : undefined}
            />
          </Card>
        </Col>
        <Col span={6}>
          <Card size="small">
            <Statistic title={t("mindpool.insight.knowledge")} value={p.knowledge_approved} />
          </Card>
        </Col>
      </Row>
      <Descriptions column={1} size="small" bordered style={{ marginBottom: 16 }}>
        <Descriptions.Item label={t("mindpool.insight.taskTypes")}>
          <Tags data={p.task_types} />
        </Descriptions.Item>
        <Descriptions.Item label={t("mindpool.insight.projects")}>
          <Tags data={p.projects} />
        </Descriptions.Item>
        <Descriptions.Item label={t("mindpool.insight.tools")}>
          <Tags data={p.tools} />
        </Descriptions.Item>
        <Descriptions.Item label={t("mindpool.insight.files")}>
          {files || "—"}
          {Object.keys(p.file_kinds).length ? (
            <div style={{ marginTop: 4 }}>
              <Tags data={p.file_kinds} />
            </div>
          ) : null}
        </Descriptions.Item>
        <Descriptions.Item label={t("mindpool.knowledgeUse.cited")}>
          {p.cited_turns ? t("mindpool.knowledgeUse.citedTurns", { n: p.cited_turns }) : "—"}
          {p.cited_titles?.length ? (
            <div style={{ marginTop: 4 }}>
              {p.cited_titles.map((c) => (
                <Tag key={c.title}>
                  {c.title}（{c.count}）
                </Tag>
              ))}
            </div>
          ) : null}
        </Descriptions.Item>
        <Descriptions.Item label={t("mindpool.knowledgeUse.reused")}>
          {p.reused ? t("mindpool.knowledgeUse.reusedText", { n: p.reused, people: p.reused_by ?? 0 }) : "—"}
          {p.reused_items?.length ? (
            <div style={{ marginTop: 4 }}>
              {p.reused_items.map((c) => (
                <Tag key={c.title}>
                  {c.title}（{c.count}）
                </Tag>
              ))}
            </div>
          ) : null}
        </Descriptions.Item>
        <Descriptions.Item label={t("mindpool.insight.reverted")}>{p.reverted}</Descriptions.Item>
        <Descriptions.Item label={t("mindpool.admin.tokens")}>{p.tokens.toLocaleString()}</Descriptions.Item>
        <Descriptions.Item label={t("mindpool.insight.weekly")}>
          {p.weekly_scores.length
            ? p.weekly_scores.map((w) => (
                <Tag key={w.week}>
                  {w.week}：{w.avg}（{w.count}）
                </Tag>
              ))
            : "—"}
        </Descriptions.Item>
      </Descriptions>
      <Typography.Title level={5}>{t("mindpool.insight.recent")}</Typography.Title>
      <List
        size="small"
        dataSource={p.recent}
        locale={{ emptyText: t("mindpool.insight.notScored") }}
        renderItem={(r) => (
          <List.Item>
            <Typography.Text>
              <Tag color={r.score >= 4 ? "green" : r.score <= 2 ? "red" : undefined}>{r.score} / 5</Tag>
              <Tag>{r.task_type}</Tag>
              {r.reason}
            </Typography.Text>
            <Typography.Text type="secondary">{dayjs.unix(r.ts).format("MM-DD HH:mm")}</Typography.Text>
          </List.Item>
        )}
      />
      <Typography.Paragraph type="secondary" style={{ marginTop: 12 }}>
        {t("mindpool.insight.disclaimer")}
      </Typography.Paragraph>
    </>
  );
}
