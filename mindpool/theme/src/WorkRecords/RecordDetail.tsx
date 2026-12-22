/** One work record: the question, the answer, the thinking, tools and files. */
import { useTranslation } from "react-i18next";
import { Collapse, Descriptions, Empty, Tag, Typography } from "antd";
import dayjs from "dayjs";
import type { WorkRecord } from "../mindpool/api";
import "../i18n";

const pre: React.CSSProperties = {
  whiteSpace: "pre-wrap",
  wordBreak: "break-word",
  background: "var(--ant-color-fill-quaternary, rgba(0,0,0,0.03))",
  padding: 8,
  borderRadius: 6,
  maxHeight: 360,
  overflow: "auto",
  fontSize: 12,
  margin: 0,
};

function Block({ label, text }: { label: string; text?: string }) {
  if (!text) return null;
  return (
    <div style={{ marginBottom: 16 }}>
      <Typography.Text strong>{label}</Typography.Text>
      <pre style={pre}>{text}</pre>
    </div>
  );
}

export default function RecordDetail({ rec }: { rec: WorkRecord }) {
  const { t } = useTranslation();
  const tokens = (rec.input_tokens ?? 0) + (rec.output_tokens ?? 0);
  return (
    <>
      <Descriptions column={1} size="small" style={{ marginBottom: 16 }}>
        {rec.user_label ? (
          <Descriptions.Item label={t("mindpool.admin.user")}>{rec.user_label}</Descriptions.Item>
        ) : null}
        <Descriptions.Item label={t("mindpool.records.time")}>
          {dayjs.unix(rec.ts).format("YYYY-MM-DD HH:mm:ss")}
        </Descriptions.Item>
        <Descriptions.Item label={t("mindpool.records.project")}>
          {rec.project?.name || rec.project?.alias || "—"}
        </Descriptions.Item>
        <Descriptions.Item label={t("mindpool.admin.model")}>{rec.model || "—"}</Descriptions.Item>
        <Descriptions.Item label={t("mindpool.admin.tokens")}>{tokens.toLocaleString()}</Descriptions.Item>
        <Descriptions.Item label={t("mindpool.records.level")}>
          {t(`mindpool.work.record.${rec.level}`)}
        </Descriptions.Item>
        {rec.outcome === "reverted" ? (
          <Descriptions.Item label={t("mindpool.records.outcome")}>
            <Tag>{t("mindpool.records.reverted")}</Tag>
          </Descriptions.Item>
        ) : null}
        {rec.redactions ? (
          <Descriptions.Item label={t("mindpool.records.redactions")}>{rec.redactions}</Descriptions.Item>
        ) : null}
      </Descriptions>
      <Block label={t("mindpool.records.question")} text={rec.question} />
      <Block label={t("mindpool.records.reasoning")} text={rec.reasoning} />
      <Block label={t("mindpool.records.answer")} text={rec.answer} />
      {rec.tools?.length ? (
        <div style={{ marginBottom: 16 }}>
          <Typography.Text strong>{t("mindpool.records.tools", { count: rec.tool_count })}</Typography.Text>
          <Collapse
            size="small"
            items={rec.tools.map((tool, i) => ({
              key: String(i),
              label: (
                <>
                  {tool.name} <Tag color={tool.status === "error" ? "red" : undefined}>{tool.status}</Tag>
                </>
              ),
              children: (
                <>
                  {tool.args ? <pre style={pre}>{tool.args}</pre> : null}
                  {tool.result ? <pre style={{ ...pre, marginTop: 8 }}>{tool.result}</pre> : null}
                  {!tool.args && !tool.result ? <Typography.Text type="secondary">—</Typography.Text> : null}
                </>
              ),
            }))}
          />
        </div>
      ) : null}
      {rec.files?.length ? (
        <div>
          <Typography.Text strong>{t("mindpool.records.files", { count: rec.file_count })}</Typography.Text>
          <Collapse
            size="small"
            items={rec.files.map((f, i) => ({
              key: String(i),
              label: (
                <>
                  {f.path} <Tag>{t(`mindpool.records.op.${f.op}`)}</Tag>
                </>
              ),
              children:
                f.content || f.diff ? (
                  <pre style={pre}>{f.content ?? f.diff}</pre>
                ) : (
                  <Typography.Text type="secondary">{t("mindpool.records.noContent")}</Typography.Text>
                ),
            }))}
          />
        </div>
      ) : null}
      {!rec.question && !rec.answer && !rec.tools?.length ? (
        <Empty description={t("mindpool.records.metadataOnly")} />
      ) : null}
    </>
  );
}
