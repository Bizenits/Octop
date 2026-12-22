/** Company server admin: skill packages employees shared, reviewed before they go out. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Collapse, Drawer, Input, Radio, Segmented, Select, Space, Switch, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { serverApi } from "../mindpool/api";
import { opsApi, type Submission } from "./api";
import { OpsSettingsCard } from "./OverviewTab";
import "../i18n";

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));
const STATUS_COLOR = { pending: "blue", approved: "green", rejected: "default" } as const;

export default function SubmissionsTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [status, setStatus] = useState("pending");
  const [rows, setRows] = useState<Submission[]>([]);
  const [groups, setGroups] = useState<{ id: string; name: string }[]>([]);
  const [open, setOpen] = useState<Submission | null>(null);
  const [audience, setAudience] = useState<string[]>([]);
  const [required, setRequired] = useState(false);
  const [stage, setStage] = useState<"official" | "pilot">("official");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setRows((await opsApi.submissions(status)).items);
    } catch (err) {
      message.error(errorText(err));
    }
  }, [status, message]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    serverApi
      .catalog()
      .then((v) => setGroups(v.groups))
      .catch(() => setGroups([]));
  }, []);

  const view = async (s: Submission) => {
    try {
      setOpen(await opsApi.submission(s.id));
      setAudience([]);
      setRequired(false);
      setStage("official");
      setNote("");
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const decide = async (approve: boolean) => {
    if (!open) return;
    if (approve && stage === "pilot" && !audience.length) {
      message.warning(t("mindpool.ops.pilotNeedsGroups"));
      return;
    }
    setBusy(true);
    try {
      if (approve) await opsApi.approve(open.id, { group_ids: audience, required, note, stage });
      else await opsApi.reject(open.id, note);
      setOpen(null);
      await load();
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Paragraph type="secondary">{t("mindpool.ops.submissionsExplain")}</Typography.Paragraph>
      <OpsSettingsCard only={["submissions_enabled"]} />
      <Segmented
        value={status}
        onChange={(v) => setStatus(String(v))}
        options={["pending", "approved", "rejected", ""].map((s) => ({
          value: s,
          label: t(s ? `mindpool.ops.${s}` : "mindpool.ops.all"),
        }))}
      />
      <Table<Submission>
        size="small"
        rowKey="id"
        dataSource={rows}
        columns={[
          { title: "", dataIndex: "ts", width: 110, render: (v: number) => dayjs.unix(v).format("MM-DD HH:mm") },
          { title: t("mindpool.catalog.name"), dataIndex: "name", width: 180 },
          { title: t("mindpool.ops.submittedBy"), dataIndex: "user_label", width: 100 },
          { title: t("mindpool.catalog.description"), dataIndex: "description", ellipsis: true },
          { title: t("mindpool.ops.note"), dataIndex: "note", ellipsis: true },
          { title: t("mindpool.ops.size"), dataIndex: "size", width: 80, render: (v: number) => `${Math.ceil(v / 1024)} KB` },
          {
            title: t("mindpool.ops.status"),
            dataIndex: "status",
            width: 90,
            render: (v: Submission["status"]) => <Tag color={STATUS_COLOR[v]}>{t(`mindpool.ops.${v}`)}</Tag>,
          },
          {
            title: "",
            key: "act",
            width: 70,
            render: (_: unknown, s: Submission) => (
              <Button size="small" onClick={() => void view(s)}>
                {t("mindpool.ops.view")}
              </Button>
            ),
          },
        ]}
      />
      <Drawer width={720} open={!!open} onClose={() => setOpen(null)} title={open?.name}>
        {open ? (
          <Space direction="vertical" style={{ width: "100%" }}>
            <Typography.Text type="secondary">
              {open.user_label} · {dayjs.unix(open.ts).format("YYYY-MM-DD HH:mm")}
            </Typography.Text>
            {open.description ? <Typography.Paragraph>{open.description}</Typography.Paragraph> : null}
            {open.note ? <Typography.Paragraph type="secondary">{open.note}</Typography.Paragraph> : null}
            <Typography.Title level={5}>{t("mindpool.ops.files")}</Typography.Title>
            <Collapse
              size="small"
              items={(open.files ?? []).map((f) => ({
                key: f.path,
                label: `${f.path} (${Math.ceil(f.size / 1024)} KB)`,
                children: f.text ? (
                  <pre style={{ whiteSpace: "pre-wrap", maxHeight: 360, overflow: "auto", margin: 0 }}>{f.text}</pre>
                ) : (
                  <Typography.Text type="secondary">—</Typography.Text>
                ),
              }))}
            />
            {open.status === "pending" ? (
              <>
                <Typography.Title level={5}>{t("mindpool.ops.approveAs")}</Typography.Title>
                <Radio.Group value={stage} onChange={(e) => setStage(e.target.value)}>
                  <Radio value="official">{t("mindpool.ops.asOfficial")}</Radio>
                  <Radio value="pilot">{t("mindpool.ops.asPilot")}</Radio>
                </Radio.Group>
                <Space>
                  {t("mindpool.ops.audience")}
                  <Select
                    mode="multiple"
                    style={{ minWidth: 280 }}
                    value={audience}
                    onChange={setAudience}
                    placeholder={t("mindpool.ops.everyone")}
                    options={groups.map((g) => ({ value: g.id, label: g.name }))}
                  />
                </Space>
                <Space>
                  <Switch size="small" checked={required} onChange={setRequired} />
                  {t("mindpool.ops.requiredInstall")}
                </Space>
                <Input.TextArea
                  rows={2}
                  value={note}
                  placeholder={t("mindpool.ops.reviewNote")}
                  onChange={(e) => setNote(e.target.value)}
                />
                <Space>
                  <Button type="primary" loading={busy} onClick={() => void decide(true)}>
                    {t("mindpool.ops.approve")}
                  </Button>
                  <Button danger loading={busy} onClick={() => void decide(false)}>
                    {t("mindpool.ops.reject")}
                  </Button>
                </Space>
              </>
            ) : open.review_note ? (
              <Typography.Paragraph>
                {t("mindpool.ops.reviewNote")}：{open.review_note}
              </Typography.Paragraph>
            ) : null}
          </Space>
        ) : null}
      </Drawer>
    </Space>
  );
}
