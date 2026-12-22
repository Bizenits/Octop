/** Company server admin: analysis settings, knowledge review and people's profiles. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  App,
  Button,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Segmented,
  Select,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import dayjs from "dayjs";
import {
  serverApi,
  type AnalysisView,
  type KnowledgeItem,
  type KnowledgeStatus,
  type PeopleOverview,
  type PeopleRow,
  type WorkProfile,
} from "../mindpool/api";
import KnowledgeAccessPanel from "../Knowledge/KnowledgeAccessPanel";
import ProfileView from "./ProfileView";
import "../i18n";

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

const ts = (v: number) => (v ? dayjs.unix(v).format("MM-DD HH:mm") : "—");
const modelKey = (m: { provider: string; model: string }) => `${m.provider}\u0000${m.model}`;

function SettingsPanel() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<AnalysisView | null>(null);
  const [form] = Form.useForm();

  const load = useCallback(async () => {
    try {
      const v = await serverApi.analysis();
      setView(v);
      form.setFieldsValue({
        ...v.settings,
        model: v.settings.model ? modelKey(v.settings) : undefined,
      });
    } catch (err) {
      message.error(errorText(err));
    }
  }, [form, message]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!view?.running) return;
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [view?.running, load]);

  const save = async () => {
    const v = await form.validateFields();
    const picked = view?.models.find((m) => modelKey(m) === v.model);
    try {
      await serverApi.saveAnalysis({
        enabled: !!v.enabled,
        provider: picked?.provider ?? "",
        model: picked?.model ?? "",
        interval_hours: v.interval_hours ?? 24,
        max_records_per_run: v.max_records_per_run ?? 200,
      });
      message.success(t("mindpool.insight.saved"));
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const run = async () => {
    try {
      const r = await serverApi.runAnalysis();
      if (!r.started) message.info(t("mindpool.insight.busy"));
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  return (
    <>
      <Typography.Paragraph type="secondary">{t("mindpool.insight.explain")}</Typography.Paragraph>
      <Form form={form} layout="vertical" style={{ maxWidth: 560 }}>
        <Form.Item name="model" label={t("mindpool.insight.model")} extra={t("mindpool.insight.modelHint")}>
          <Select
            allowClear
            options={(view?.models ?? []).map((m) => ({
              value: modelKey(m),
              label: `${m.name || m.model}（${m.provider}）`,
            }))}
          />
        </Form.Item>
        <Form.Item name="enabled" label={t("mindpool.insight.enabled")} valuePropName="checked">
          <Switch />
        </Form.Item>
        <Space size={16}>
          <Form.Item name="interval_hours" label={t("mindpool.insight.interval")}>
            <InputNumber min={1} max={168} style={{ width: 160 }} />
          </Form.Item>
          <Form.Item name="max_records_per_run" label={t("mindpool.insight.maxRecords")}>
            <InputNumber min={1} max={5000} style={{ width: 160 }} />
          </Form.Item>
        </Space>
        <Space>
          <Button type="primary" onClick={() => void save()}>
            {t("mindpool.insight.save")}
          </Button>
          <Button loading={view?.running} onClick={() => void run()}>
            {t("mindpool.insight.runNow", { count: view?.pending ?? 0 })}
          </Button>
        </Space>
      </Form>
      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.insight.runs")}
      </Typography.Title>
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={view?.runs ?? []}
        columns={[
          { title: t("mindpool.records.time"), dataIndex: "started_at", render: ts },
          {
            title: t("mindpool.insight.how"),
            dataIndex: "source",
            render: (v: string) => t(`mindpool.insight.source.${v}`, { defaultValue: v }),
          },
          {
            title: t("mindpool.admin.state"),
            key: "s",
            render: (_: unknown, r: AnalysisView["runs"][number]) => (
              <>
                <Tag color={r.status === "ok" ? "green" : r.status === "error" ? "red" : "blue"}>
                  {t(`mindpool.insight.status.${r.status}`)}
                </Tag>
                {r.error}
              </>
            ),
          },
          { title: t("mindpool.insight.records"), dataIndex: "records" },
          { title: t("mindpool.insight.items"), dataIndex: "items" },
          { title: t("mindpool.admin.tokens"), dataIndex: "tokens" },
        ]}
      />
    </>
  );
}

function KnowledgePanel() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [status, setStatus] = useState<KnowledgeStatus>("pending");
  const [rows, setRows] = useState<KnowledgeItem[]>([]);
  const [editing, setEditing] = useState<KnowledgeItem | null>(null);
  const [groups, setGroups] = useState<{ id: string; name: string }[]>([]);
  const [form] = Form.useForm();

  const load = useCallback(async () => {
    try {
      setRows(await serverApi.knowledge(status));
    } catch (err) {
      message.error(errorText(err));
    }
  }, [status, message]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    serverApi
      .knowledgeAccess()
      .then((v) => setGroups(v.groups))
      .catch(() => undefined);
  }, []);

  const set = async (item: KnowledgeItem, patch: Partial<KnowledgeItem>) => {
    try {
      await serverApi.patchKnowledge(item.id, patch);
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const saveEdit = async () => {
    if (!editing) return;
    const v = await form.validateFields();
    await set(editing, {
      title: v.title,
      content: v.content,
      kind: v.kind,
      tags: String(v.tags ?? "")
        .split(/[,，\s]+/)
        .filter(Boolean)
        .slice(0, 5),
    });
    setEditing(null);
  };

  const download = async () => {
    try {
      const blob = await serverApi.exportKnowledge();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "mindpool-knowledge.md";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      message.error(errorText(err));
    }
  };

  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Segmented
          value={status}
          onChange={(v) => setStatus(v as KnowledgeStatus)}
          options={(["pending", "approved", "rejected"] as const).map((s) => ({
            value: s,
            label: t(`mindpool.insight.kStatus.${s}`),
          }))}
        />
        <Button onClick={() => void download()}>{t("mindpool.insight.export")}</Button>
      </Space>
      <Table<KnowledgeItem>
        rowKey="id"
        size="small"
        dataSource={rows}
        pagination={{ pageSize: 20 }}
        expandable={{
          expandedRowRender: (k) => (
            <Typography.Paragraph style={{ whiteSpace: "pre-wrap", margin: 0 }}>{k.content}</Typography.Paragraph>
          ),
        }}
        columns={[
          { title: t("mindpool.insight.title"), dataIndex: "title" },
          {
            title: t("mindpool.insight.kind"),
            dataIndex: "kind",
            width: 100,
            render: (v: string) => <Tag>{t(`mindpool.insight.kinds.${v}`)}</Tag>,
          },
          {
            title: t("mindpool.insight.tags"),
            dataIndex: "tags",
            width: 180,
            render: (v: string[]) => v.map((x) => <Tag key={x}>{x}</Tag>),
          },
          { title: t("mindpool.insight.from"), dataIndex: "user_label", width: 110 },
          { title: t("mindpool.records.project"), dataIndex: "project", width: 120 },
          {
            title: t("mindpool.knowledge.audience"),
            key: "groups",
            width: 180,
            render: (_: unknown, k: KnowledgeItem) => (
              <Select
                mode="multiple"
                size="small"
                style={{ width: "100%" }}
                value={k.group_ids}
                placeholder={t("mindpool.dept.everyone")}
                onChange={(group_ids: string[]) => void set(k, { group_ids })}
                options={groups.map((g) => ({ value: g.id, label: g.name }))}
              />
            ),
          },
          { title: t("mindpool.records.time"), dataIndex: "created_at", width: 110, render: ts },
          {
            title: "",
            key: "act",
            width: 200,
            render: (_: unknown, k: KnowledgeItem) => (
              <Space size={4}>
                {k.status !== "approved" ? (
                  <Button size="small" type="primary" onClick={() => void set(k, { status: "approved" })}>
                    {t("mindpool.insight.approve")}
                  </Button>
                ) : null}
                {k.status !== "rejected" ? (
                  <Button size="small" onClick={() => void set(k, { status: "rejected" })}>
                    {t("mindpool.insight.reject")}
                  </Button>
                ) : null}
                <Button
                  size="small"
                  type="link"
                  onClick={() => {
                    setEditing(k);
                    form.setFieldsValue({ ...k, tags: k.tags.join(", ") });
                  }}
                >
                  {t("mindpool.insight.edit")}
                </Button>
              </Space>
            ),
          },
        ]}
      />
      <Modal open={!!editing} width={720} title={t("mindpool.insight.edit")} onCancel={() => setEditing(null)} onOk={() => void saveEdit()}>
        <Form form={form} layout="vertical">
          <Form.Item name="title" label={t("mindpool.insight.title")} rules={[{ required: true, max: 80 }]}>
            <Input />
          </Form.Item>
          <Form.Item name="kind" label={t("mindpool.insight.kind")}>
            <Select
              options={(["knowledge", "practice", "prompt", "template"] as const).map((v) => ({
                value: v,
                label: t(`mindpool.insight.kinds.${v}`),
              }))}
            />
          </Form.Item>
          <Form.Item name="tags" label={t("mindpool.insight.tags")}>
            <Input />
          </Form.Item>
          <Form.Item name="content" label={t("mindpool.insight.content")} rules={[{ required: true }]}>
            <Input.TextArea rows={10} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

export function PeoplePanel({ team = false }: { team?: boolean }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [days, setDays] = useState(30);
  const [data, setData] = useState<PeopleOverview | null>(null);
  const [open, setOpen] = useState<WorkProfile | null>(null);

  useEffect(() => {
    (team ? serverApi.teamProfiles(days) : serverApi.profiles(days))
      .then(setData)
      .catch((err: unknown) => message.error(errorText(err)));
  }, [days, message, team]);

  const show = async (r: PeopleRow) => {
    try {
      setOpen(await (team ? serverApi.teamProfile : serverApi.profile)(r.user_id, days));
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const total = data?.daily.reduce((a, d) => a + d.records, 0) ?? 0;
  return (
    <>
      <Space style={{ marginBottom: 12 }} wrap>
        <Select
          value={days}
          style={{ width: 140 }}
          onChange={setDays}
          options={[7, 30, 90, 365].map((d) => ({ value: d, label: t("mindpool.admin.days", { count: d }) }))}
        />
        <Typography.Text>
          {t("mindpool.insight.summary", { people: data?.people.length ?? 0, records: total })}
        </Typography.Text>
      </Space>
      <Table<PeopleRow>
        rowKey="user_id"
        size="small"
        dataSource={data?.people ?? []}
        pagination={{ pageSize: 50 }}
        onRow={(r) => ({ onClick: () => void show(r), style: { cursor: "pointer" } })}
        columns={[
          { title: t("mindpool.admin.user"), dataIndex: "user_label" },
          { title: t("mindpool.insight.records"), dataIndex: "records", sorter: (a, b) => a.records - b.records },
          { title: t("mindpool.insight.activeDays"), dataIndex: "active_days", sorter: (a, b) => a.active_days - b.active_days },
          { title: t("mindpool.insight.projects"), dataIndex: "projects" },
          { title: t("mindpool.insight.filesCol"), dataIndex: "files" },
          { title: t("mindpool.insight.reverted"), dataIndex: "reverted" },
          {
            title: t("mindpool.insight.avgScore"),
            dataIndex: "avg_score",
            sorter: (a, b) => (a.avg_score ?? 0) - (b.avg_score ?? 0),
            render: (v: number | null, r: PeopleRow) => (v === null ? "—" : `${v}（${r.scored}）`),
          },
          { title: t("mindpool.insight.knowledge"), dataIndex: "knowledge_approved" },
          {
            title: t("mindpool.admin.tokens"),
            dataIndex: "tokens",
            render: (v: number) => v.toLocaleString(),
            sorter: (a, b) => a.tokens - b.tokens,
          },
        ]}
      />
      <Drawer open={!!open} width={760} title={open?.user_label} onClose={() => setOpen(null)}>
        {open ? <ProfileView p={open} /> : null}
      </Drawer>
    </>
  );
}

export default function InsightsTab() {
  const { t } = useTranslation();
  return (
    <Tabs
      size="small"
      items={[
        { key: "people", label: t("mindpool.insight.tabs.people"), children: <PeoplePanel /> },
        { key: "knowledge", label: t("mindpool.insight.tabs.knowledge"), children: <KnowledgePanel /> },
        { key: "access", label: t("mindpool.knowledge.accessTab"), children: <KnowledgeAccessPanel /> },
        { key: "settings", label: t("mindpool.insight.tabs.settings"), children: <SettingsPanel /> },
      ]}
    />
  );
}
