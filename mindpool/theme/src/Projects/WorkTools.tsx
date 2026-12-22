/** Batch 13 panels of a project: timeline, full-text search, scheduled tasks. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Empty, Form, Input, List, Modal, Popconfirm, Select, Switch, Tag, Timeline, Typography } from "antd";
import dayjs from "dayjs";
import { request } from "@/api/request";
import { octopCronApi } from "@/api/modules/cronjob";
import type { OctopCronRow } from "@/api/types/cronjob";
import type { Project } from "../mindpool/api";
import { opsApi } from "../Ops/api";
import "../i18n";
import styles from "./projects.module.less";

const enc = encodeURIComponent;
const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));

export interface TimelineTurn {
  thread_id: string;
  title: string;
  question: string;
  answer: string;
  started_at: number;
  ended_at: number;
  steps: { id: string; tool: string; args: string; status: "running" | "done" | "error"; at: number }[];
  rating?: "up" | "down";
  comment?: string;
}

export const toolsApi = {
  timeline: (id: string) =>
    request<{ turns: TimelineTurn[]; feedback?: boolean }>(`/mindpool/projects/${enc(id)}/timeline?limit=10`),
  search: (id: string, q: string) =>
    request<{ hits: { path: string; snippet: string }[] }>(`/mindpool/projects/${enc(id)}/search?q=${enc(q)}`),
  removeOffice: (id: string, path: string) =>
    request<{ removed: boolean }>(`/mindpool/projects/${enc(id)}/office/remove`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    }),
};

const STEP_COLOR = { running: "blue", done: "green", error: "red" } as const;

export function TimelinePanel({ project, onOpenChat }: { project: Project; onOpenChat?: (threadId: string) => void }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [turns, setTurns] = useState<TimelineTurn[] | null>(null);
  const [canRate, setCanRate] = useState(false);
  const [rating, setRating] = useState<TimelineTurn | null>(null);
  const [comment, setComment] = useState("");
  const load = useCallback(async () => {
    try {
      const got = await toolsApi.timeline(project.project_id);
      setTurns(got.turns);
      setCanRate(!!got.feedback);
    } catch {
      setTurns([]);
    }
  }, [project.project_id]);
  useEffect(() => {
    void load();
    // a running turn keeps growing; refresh while the panel is open
    const timer = window.setInterval(() => void load(), 5000);
    return () => window.clearInterval(timer);
  }, [load]);
  const rate = async (turn: TimelineTurn, value: "up" | "down" | "none", text = "") => {
    try {
      await opsApi.rate(project.project_id, { thread_id: turn.thread_id, turn_at: turn.started_at, rating: value, comment: text });
      message.success(t("mindpool.ops.rated"));
      setRating(null);
      setComment("");
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };
  if (!turns) return null;
  if (!turns.length) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("mindpool.projectTools.noTimeline")} />;
  return (
    <div>
      <Typography.Paragraph type="secondary" className={styles.muted}>
        {t("mindpool.projectTools.stopHint")}
      </Typography.Paragraph>
      {turns.map((turn) => {
        const running = turn.steps.some((s) => s.status === "running");
        return (
          <div key={`${turn.thread_id}-${turn.started_at}`} style={{ marginBottom: 16 }}>
            <div className={styles.turnHead}>
              <span>{dayjs.unix(turn.started_at).format("MM-DD HH:mm")}</span>
              <span className={styles.turnTitle}>{turn.question || turn.title || t("mindpool.home.untitled")}</span>
              {running ? <Tag color="blue">{t("mindpool.projectTools.running")}</Tag> : null}
              {onOpenChat ? (
                <Button size="small" type="link" onClick={() => onOpenChat(turn.thread_id)}>
                  {t("mindpool.projectTools.openChat")}
                </Button>
              ) : null}
              {canRate && !running && turn.answer ? (
                <>
                  <Button
                    size="small"
                    type={turn.rating === "up" ? "primary" : "text"}
                    title={t("mindpool.ops.rateUp")}
                    onClick={() => void rate(turn, turn.rating === "up" ? "none" : "up")}
                  >
                    👍
                  </Button>
                  <Button
                    size="small"
                    type={turn.rating === "down" ? "primary" : "text"}
                    danger={turn.rating === "down"}
                    title={t("mindpool.ops.rateDown")}
                    onClick={() => {
                      setComment(turn.comment ?? "");
                      setRating(turn);
                    }}
                  >
                    👎
                  </Button>
                </>
              ) : null}
            </div>
            {turn.steps.length ? (
              <Timeline
                style={{ marginTop: 8 }}
                items={turn.steps.map((s) => ({
                  color: STEP_COLOR[s.status],
                  children: (
                    <span>
                      <b>{t(`mindpool.projectTools.tool.${s.tool}`, { defaultValue: s.tool })}</b>{" "}
                      <span className={styles.muted}>{s.args}</span>
                    </span>
                  ),
                }))}
              />
            ) : (
              <Typography.Text type="secondary">{t("mindpool.projectTools.noSteps")}</Typography.Text>
            )}
            {turn.answer ? <Typography.Paragraph ellipsis={{ rows: 2 }}>{turn.answer}</Typography.Paragraph> : null}
          </div>
        );
      })}
      <Modal
        open={!!rating}
        title={t("mindpool.ops.rateDown")}
        onOk={() => rating && void rate(rating, "down", comment)}
        onCancel={() => setRating(null)}
      >
        <Input.TextArea rows={3} value={comment} placeholder={t("mindpool.ops.rateComment")} onChange={(e) => setComment(e.target.value)} />
      </Modal>
    </div>
  );
}

export function SearchPanel({ project, onOpen }: { project: Project; onOpen: (path: string) => void }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [hits, setHits] = useState<{ path: string; snippet: string }[] | null>(null);
  const [busy, setBusy] = useState(false);
  const search = async (q: string) => {
    if (!q.trim()) return;
    setBusy(true);
    try {
      setHits((await toolsApi.search(project.project_id, q)).hits);
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  const copy = async (path: string) => {
    try {
      await navigator.clipboard.writeText(`@${path}`);
      message.success(t("mindpool.projectTools.copied"));
    } catch {
      message.info(`@${path}`);
    }
  };
  return (
    <>
      <Input.Search placeholder={t("mindpool.projectTools.searchHint")} loading={busy} onSearch={(q) => void search(q)} allowClear />
      <Typography.Paragraph type="secondary" className={styles.muted} style={{ marginTop: 8 }}>
        {t("mindpool.projectTools.searchExplain")}
      </Typography.Paragraph>
      {hits === null ? null : hits.length ? (
        <List
          size="small"
          dataSource={hits}
          renderItem={(h) => (
            <List.Item
              actions={[
                <Button key="o" size="small" onClick={() => onOpen(h.path)}>
                  {t("mindpool.projects.open")}
                </Button>,
                <Button key="c" size="small" onClick={() => void copy(h.path)}>
                  {t("mindpool.projectTools.mention")}
                </Button>,
              ]}
            >
              <List.Item.Meta title={h.path} description={<span className={styles.muted}>{h.snippet}</span>} />
            </List.Item>
          )}
        />
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("mindpool.projectTools.noHits")} />
      )}
    </>
  );
}

const PRESETS = [
  { value: "cron:0 9 * * 1-5", key: "weekday9" },
  { value: "cron:0 9 * * *", key: "daily9" },
  { value: "cron:0 17 * * 5", key: "friday17" },
  { value: "interval:3600", key: "hourly" },
];

export function SchedulePanel({ project }: { project: Project }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [jobs, setJobs] = useState<OctopCronRow[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [form] = Form.useForm<{ name: string; trigger: string; custom: string; prompt: string }>();
  const load = useCallback(async () => {
    try {
      setJobs(await octopCronApi.list(project.agent_id));
    } catch (err) {
      message.error(errorText(err));
      setJobs([]);
    }
  }, [message, project.agent_id]);
  useEffect(() => {
    void load();
  }, [load]);
  const run = async (work: () => Promise<unknown>) => {
    try {
      await work();
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };
  const create = async () => {
    const v = await form.validateFields();
    const trigger = v.trigger === "custom" ? `cron:${v.custom.trim()}` : v.trigger;
    await run(() =>
      octopCronApi.create(project.agent_id, {
        name: v.name,
        trigger,
        prompt: v.prompt,
        fresh_thread: true,
        enabled: true,
      } as never),
    );
    setAdding(false);
    form.resetFields();
  };
  if (!jobs) return null;
  return (
    <>
      <Typography.Paragraph type="secondary" className={styles.muted}>
        {t("mindpool.projectTools.scheduleExplain")}
      </Typography.Paragraph>
      <Button type="primary" size="small" onClick={() => setAdding(true)} style={{ marginBottom: 8 }}>
        {t("mindpool.projectTools.addSchedule")}
      </Button>
      {jobs.length ? (
        <List
          size="small"
          dataSource={jobs}
          renderItem={(j) => (
            <List.Item
              actions={[
                <Switch
                  key="e"
                  size="small"
                  checked={j.enabled}
                  onChange={(enabled) => void run(() => octopCronApi.patch(project.agent_id, j.id, { enabled } as never))}
                />,
                <Button key="r" size="small" onClick={() => void run(() => octopCronApi.runNow(project.agent_id, j.id))}>
                  {t("mindpool.projectTools.runNow")}
                </Button>,
                <Popconfirm key="d" title={t("mindpool.projectTools.deleteSchedule")} onConfirm={() => void run(() => octopCronApi.delete(project.agent_id, j.id))}>
                  <Button size="small" danger>
                    {t("mindpool.projectTools.delete")}
                  </Button>
                </Popconfirm>,
              ]}
            >
              <List.Item.Meta
                title={j.name || j.prompt.slice(0, 30)}
                description={
                  <span className={styles.muted}>
                    {j.trigger}
                    {j.last_run_at ? ` · ${t("mindpool.projectTools.lastRun", { time: dayjs.unix(j.last_run_at).format("MM-DD HH:mm"), status: j.last_status ?? "" })}` : ""}
                  </span>
                }
              />
            </List.Item>
          )}
        />
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("mindpool.projectTools.noSchedules")} />
      )}
      <Modal open={adding} title={t("mindpool.projectTools.addSchedule")} onOk={() => void create()} onCancel={() => setAdding(false)}>
        <Form form={form} layout="vertical" initialValues={{ trigger: PRESETS[0].value }}>
          <Form.Item name="name" label={t("mindpool.projectTools.scheduleName")} rules={[{ required: true, max: 60 }]}>
            <Input />
          </Form.Item>
          <Form.Item name="trigger" label={t("mindpool.projectTools.when")}>
            <Select
              options={[
                ...PRESETS.map((p) => ({ value: p.value, label: t(`mindpool.projectTools.presets.${p.key}`) })),
                { value: "custom", label: t("mindpool.projectTools.presets.custom") },
              ]}
            />
          </Form.Item>
          <Form.Item noStyle shouldUpdate>
            {() =>
              form.getFieldValue("trigger") === "custom" ? (
                <Form.Item name="custom" label={t("mindpool.projectTools.cron")} rules={[{ required: true }]}>
                  <Input placeholder="0 9 * * 1-5" />
                </Form.Item>
              ) : null
            }
          </Form.Item>
          <Form.Item name="prompt" label={t("mindpool.projectTools.prompt")} rules={[{ required: true, max: 4000 }]}>
            <Input.TextArea rows={4} placeholder={t("mindpool.projectTools.promptHint")} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

export function OfficeRemoveButton({ project, path, onDone }: { project: Project; path: string; onDone: () => void }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  return (
    <Popconfirm
      title={t("mindpool.projectTools.removeOffice")}
      onConfirm={async () => {
        try {
          await toolsApi.removeOffice(project.project_id, path);
          onDone();
        } catch (err) {
          message.error(errorText(err));
        }
      }}
    >
      <Button size="small" danger>
        {t("mindpool.projectTools.delete")}
      </Button>
    </Popconfirm>
  );
}

