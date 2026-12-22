/** Company server admin: ratings of answers, and what was done about them. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Input, Segmented, Space, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { opsApi, type Feedback } from "./api";
import { OpsSettingsCard } from "./OverviewTab";
import "../i18n";

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));

export default function FeedbackTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [status, setStatus] = useState("open");
  const [rating, setRating] = useState("down");
  const [rows, setRows] = useState<Feedback[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const load = useCallback(async () => {
    try {
      setRows((await opsApi.feedback(status, rating)).items);
    } catch (err) {
      message.error(errorText(err));
    }
  }, [status, rating, message]);
  useEffect(() => {
    void load();
  }, [load]);
  const handle = async (f: Feedback, next: "open" | "handled") => {
    try {
      await opsApi.handle(f.id, next, notes[f.id] ?? f.note);
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Paragraph type="secondary">{t("mindpool.ops.feedbackExplain")}</Typography.Paragraph>
      <OpsSettingsCard only={["feedback_enabled"]} />
      <Space wrap>
        <Segmented
          value={status}
          onChange={(v) => setStatus(String(v))}
          options={[
            { value: "open", label: t("mindpool.ops.open") },
            { value: "handled", label: t("mindpool.ops.handled") },
            { value: "", label: t("mindpool.ops.all") },
          ]}
        />
        <Segmented
          value={rating}
          onChange={(v) => setRating(String(v))}
          options={[
            { value: "down", label: t("mindpool.ops.down") },
            { value: "up", label: t("mindpool.ops.up") },
            { value: "", label: t("mindpool.ops.all") },
          ]}
        />
      </Space>
      <Table<Feedback>
        size="small"
        rowKey="id"
        dataSource={rows}
        expandable={{
          expandedRowRender: (f) => (
            <div>
              <Typography.Paragraph>
                <b>{t("mindpool.ops.question")}：</b>
                {f.question}
              </Typography.Paragraph>
              <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>
                <b>{t("mindpool.ops.answer")}：</b>
                {f.answer}
              </Typography.Paragraph>
            </div>
          ),
        }}
        columns={[
          { title: "", dataIndex: "ts", width: 110, render: (v: number) => dayjs.unix(v).format("MM-DD HH:mm") },
          {
            title: t("mindpool.ops.rating"),
            dataIndex: "rating",
            width: 60,
            render: (v: string) => <Tag color={v === "up" ? "green" : "red"}>{t(`mindpool.ops.${v}`)}</Tag>,
          },
          { title: t("mindpool.ops.who"), dataIndex: "user_label", width: 100 },
          { title: t("mindpool.ops.project"), dataIndex: "project_name", width: 120, ellipsis: true },
          { title: t("mindpool.ops.question"), dataIndex: "question", ellipsis: true },
          { title: t("mindpool.ops.comment"), dataIndex: "comment", ellipsis: true },
          {
            title: t("mindpool.ops.note"),
            key: "note",
            width: 200,
            render: (_: unknown, f: Feedback) => (
              <Input
                size="small"
                defaultValue={f.note}
                onChange={(e) => setNotes((n) => ({ ...n, [f.id]: e.target.value }))}
              />
            ),
          },
          {
            title: "",
            key: "act",
            width: 110,
            render: (_: unknown, f: Feedback) =>
              f.status === "open" ? (
                <Button size="small" type="primary" onClick={() => void handle(f, "handled")}>
                  {t("mindpool.ops.markHandled")}
                </Button>
              ) : (
                <Button size="small" onClick={() => void handle(f, "open")}>
                  {t("mindpool.ops.reopen")}
                </Button>
              ),
          },
        ]}
      />
    </Space>
  );
}
