/** Company server admin: jobs the server runs on a schedule (batch 15). */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  Alert, App, Button, Checkbox, Drawer, Form, Input, InputNumber, Popconfirm, Select, Space, Switch, Table, Tag,
  Typography,
} from "antd";
import dayjs from "dayjs";
import { collabApi, scheduleText, type Job, type JobBody, type JobRun } from "./api";
import "../i18n";

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));
const EMPTY: JobBody = {
  name: "",
  prompt: "",
  schedule: { kind: "weekdays", time: "09:00", weekday: 0, every_hours: 24 },
  use_knowledge: true,
  knowledge_query: "",
  group_ids: [],
  robots: false,
  enabled: true,
};

export default function JobsTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [data, setData] = useState<Awaited<ReturnType<typeof collabApi.jobs>> | null>(null);
  const [edit, setEdit] = useState<{ id: string; body: JobBody } | null>(null);
  const [runs, setRuns] = useState<{ job: Job; items: JobRun[] } | null>(null);
  const load = useCallback(async () => {
    try {
      setData(await collabApi.jobs());
    } catch (err) {
      message.error(errorText(err));
    }
  }, [message]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    if (!data?.items.some((j) => j.running)) return;
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [data, load]);

  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };
  const save = async () => {
    if (!edit) return;
    await act(() => (edit.id ? collabApi.saveJob(edit.id, edit.body) : collabApi.addJob(edit.body)));
    setEdit(null);
  };
  const showRuns = async (job: Job) => {
    try {
      setRuns({ job, items: (await collabApi.jobRuns(job.id)).items });
    } catch (err) {
      message.error(errorText(err));
    }
  };
  if (!data) return null;
  const set = (patch: Partial<JobBody>) => edit && setEdit({ ...edit, body: { ...edit.body, ...patch } });
  const sched = (patch: Partial<JobBody["schedule"]>) => edit && set({ schedule: { ...edit.body.schedule, ...patch } });

  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Paragraph type="secondary">{t("mindpool.collab.jobsExplain")}</Typography.Paragraph>
      {!data.model_ready ? <Alert type="warning" showIcon message={t("mindpool.collab.needModel")} /> : null}
      <Button type="primary" onClick={() => setEdit({ id: "", body: EMPTY })}>
        {t("mindpool.collab.addJob")}
      </Button>
      <Table<Job>
        size="small"
        rowKey="id"
        dataSource={data.items}
        pagination={false}
        columns={[
          { title: t("mindpool.collab.jobName"), dataIndex: "name", width: 160 },
          { title: t("mindpool.collab.when"), key: "s", width: 140, render: (_: unknown, j: Job) => scheduleText(j.schedule, t) },
          {
            title: t("mindpool.collab.next"),
            dataIndex: "next_at",
            width: 120,
            render: (v: number, j: Job) => (j.enabled ? dayjs.unix(v).format("MM-DD HH:mm") : <Tag>{t("mindpool.collab.paused")}</Tag>),
          },
          {
            title: t("mindpool.collab.goesTo"),
            key: "to",
            render: (_: unknown, j: Job) => (
              <Space size={2} wrap>
                {j.group_ids.map((g) => (
                  <Tag key={g}>{data.groups.find((x) => x.id === g)?.name ?? g}</Tag>
                ))}
                {j.robots ? <Tag color="blue">{t("mindpool.collab.robots")}</Tag> : null}
              </Space>
            ),
          },
          {
            title: t("mindpool.collab.last"),
            key: "last",
            width: 140,
            render: (_: unknown, j: Job) =>
              j.running ? (
                <Tag color="blue">{t("mindpool.collab.running")}</Tag>
              ) : j.last ? (
                <Tag color={j.last.status === "ok" ? "green" : "red"} title={j.last.error}>
                  {dayjs.unix(j.last.started_at).format("MM-DD HH:mm")}
                </Tag>
              ) : (
                "—"
              ),
          },
          {
            title: "",
            key: "act",
            width: 240,
            render: (_: unknown, j: Job) => (
              <Space size={4}>
                <Button size="small" disabled={j.running} onClick={() => void act(() => collabApi.runJob(j.id))}>
                  {t("mindpool.collab.runNow")}
                </Button>
                <Button size="small" onClick={() => void showRuns(j)}>
                  {t("mindpool.collab.runs")}
                </Button>
                <Button size="small" onClick={() => setEdit({ id: j.id, body: { ...EMPTY, ...j } })}>
                  {t("mindpool.collab.edit")}
                </Button>
                <Popconfirm title={t("mindpool.collab.deleteJob")} onConfirm={() => void act(() => collabApi.deleteJob(j.id))}>
                  <Button size="small" danger type="link">
                    {t("mindpool.collab.delete")}
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <Drawer
        width={620}
        open={!!edit}
        onClose={() => setEdit(null)}
        title={edit?.id ? t("mindpool.collab.edit") : t("mindpool.collab.addJob")}
        extra={
          <Button type="primary" disabled={!edit?.body.name || !edit?.body.prompt} onClick={() => void save()}>
            {t("mindpool.collab.save")}
          </Button>
        }
      >
        {edit ? (
          <Form layout="vertical">
            <Form.Item label={t("mindpool.collab.jobName")}>
              <Input value={edit.body.name} onChange={(e) => set({ name: e.target.value })} />
            </Form.Item>
            <Form.Item label={t("mindpool.collab.prompt")} extra={t("mindpool.collab.promptHint")}>
              <Input.TextArea rows={6} value={edit.body.prompt} onChange={(e) => set({ prompt: e.target.value })} />
            </Form.Item>
            <Form.Item label={t("mindpool.collab.when")}>
              <Space wrap>
                <Select
                  value={edit.body.schedule.kind}
                  style={{ width: 120 }}
                  onChange={(kind) => sched({ kind })}
                  options={(["weekdays", "daily", "weekly", "hours"] as const).map((k) => ({
                    value: k,
                    label: t(`mindpool.collab.kind.${k}`),
                  }))}
                />
                {edit.body.schedule.kind === "weekly" ? (
                  <Select
                    value={edit.body.schedule.weekday}
                    style={{ width: 100 }}
                    onChange={(weekday) => sched({ weekday })}
                    options={[0, 1, 2, 3, 4, 5, 6].map((d) => ({ value: d, label: t(`mindpool.collab.weekday.${d}`) }))}
                  />
                ) : null}
                {edit.body.schedule.kind === "hours" ? (
                  <InputNumber
                    min={1}
                    max={168}
                    value={edit.body.schedule.every_hours}
                    addonAfter={t("mindpool.collab.hours")}
                    onChange={(v) => typeof v === "number" && sched({ every_hours: v })}
                  />
                ) : (
                  <Input style={{ width: 90 }} value={edit.body.schedule.time} onChange={(e) => sched({ time: e.target.value })} />
                )}
              </Space>
            </Form.Item>
            <Form.Item>
              <Checkbox checked={edit.body.use_knowledge} onChange={(e) => set({ use_knowledge: e.target.checked })}>
                {t("mindpool.collab.useKnowledge")}
              </Checkbox>
              {edit.body.use_knowledge ? (
                <Input
                  style={{ marginTop: 8 }}
                  value={edit.body.knowledge_query}
                  placeholder={t("mindpool.collab.queryPlaceholder")}
                  onChange={(e) => set({ knowledge_query: e.target.value })}
                />
              ) : null}
            </Form.Item>
            <Form.Item label={t("mindpool.collab.goesTo")} extra={t("mindpool.collab.goesToHint")}>
              <Select
                mode="multiple"
                value={edit.body.group_ids}
                onChange={(group_ids) => set({ group_ids })}
                options={data.groups.map((g) => ({ value: g.id, label: g.name }))}
              />
            </Form.Item>
            <Form.Item>
              <Checkbox checked={edit.body.robots} disabled={!data.robots} onChange={(e) => set({ robots: e.target.checked })}>
                {t("mindpool.collab.toRobots", { n: data.robots })}
              </Checkbox>
            </Form.Item>
            <Form.Item>
              <Space>
                <Switch checked={edit.body.enabled} onChange={(enabled) => set({ enabled })} />
                {t("mindpool.collab.enabled")}
              </Space>
            </Form.Item>
          </Form>
        ) : null}
      </Drawer>
      <Drawer width={680} open={!!runs} onClose={() => setRuns(null)} title={runs?.job.name}>
        {runs?.items.map((r) => (
          <div key={r.id} style={{ marginBottom: 16 }}>
            <Space>
              {dayjs.unix(r.started_at).format("MM-DD HH:mm")}
              <Tag color={r.status === "ok" ? "green" : r.status === "running" ? "blue" : "red"}>{r.status}</Tag>
              <Typography.Text type="secondary">{r.trigger}</Typography.Text>
            </Space>
            <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }} ellipsis={{ rows: 6, expandable: true }}>
              {r.error || r.output}
            </Typography.Paragraph>
          </div>
        ))}
      </Drawer>
    </Space>
  );
}
