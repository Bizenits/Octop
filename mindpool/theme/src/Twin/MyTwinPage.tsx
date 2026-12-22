/** Company server: an employee's own digital twin. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Button, Empty, Form, Input, Modal, Popconfirm, Select, Space, Spin, Switch, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import PageShell from "@/layouts/PageShell";
import { serverApi, type MyTwin, type TwinItem, type TwinKind } from "../mindpool/api";
import TwinSources from "./TwinSources";
import "../i18n";

const KINDS: TwinKind[] = ["habit", "practice", "prompt", "template"];
const POLL_MS = 3000;
const text = (err: unknown) => (err instanceof Error ? err.message : String(err));

export default function MyTwinPage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<MyTwin | null>(null);
  const [editing, setEditing] = useState<Partial<TwinItem> | null>(null);
  const [name, setName] = useState("");
  const [form] = Form.useForm();

  const run = useCallback(
    async (fn: () => Promise<MyTwin>) => {
      try {
        const v = await fn();
        setView(v);
        setName(v.twin?.name ?? "");
        return true;
      } catch (err) {
        message.error(text(err));
        return false;
      }
    },
    [message],
  );

  useEffect(() => {
    void run(serverApi.myTwin);
  }, [run]);

  const running = !!view?.running;
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => void run(serverApi.myTwin), POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, run]);

  const shell = (body: React.ReactNode) => (
    <PageShell title={t("mindpool.twin.title")} subtitle={t("mindpool.twin.subtitle")}>
      {body}
    </PageShell>
  );
  if (!view) return shell(<Spin />);
  if (!view.enabled) return shell(<Empty description={t("mindpool.twin.closed")} />);

  const about = (
    <ul style={{ margin: 0, paddingLeft: 18 }}>
      {["about1", "about2", "about3", "about4"].map((k) => (
        <li key={k}>{t(`mindpool.twin.${k}`)}</li>
      ))}
    </ul>
  );
  const { twin } = view;
  if (!twin)
    return shell(
      <Space direction="vertical" size={16} style={{ maxWidth: 760 }}>
        <Alert type="info" message={t("mindpool.twin.aboutTitle")} description={about} />
        {view.unread === 0 ? <Typography.Text type="secondary">{t("mindpool.twin.noRecords")}</Typography.Text> : null}
        <Button type="primary" disabled={view.unread === 0} onClick={() => void run(serverApi.refreshTwin)}>
          {t("mindpool.twin.start")}
        </Button>
      </Space>,
    );

  const frozen = twin.status === "frozen";
  const open = (item: Partial<TwinItem>) => {
    setEditing(item);
    form.setFieldsValue({ kind: item.kind ?? "practice", title: item.title ?? "", content: item.content ?? "" });
  };
  const save = async () => {
    const v = (await form.validateFields()) as Pick<TwinItem, "kind" | "title" | "content">;
    const id = editing?.id;
    if (await run(() => (id ? serverApi.patchTwinItem(id, v) : serverApi.addTwinItem(v)))) setEditing(null);
  };

  return shell(
    <>
      {frozen ? <Alert type="warning" message={t("mindpool.twin.frozen")} style={{ marginBottom: 12 }} /> : null}
      {view.running ? <Alert type="info" message={t("mindpool.twin.running")} style={{ marginBottom: 12 }} /> : null}
      {twin.error && !view.running ? <Alert type="error" message={twin.error} style={{ marginBottom: 12 }} /> : null}
      <Space wrap style={{ marginBottom: 12 }}>
        <Input
          style={{ width: 240 }}
          addonBefore={t("mindpool.twin.name")}
          maxLength={40}
          value={name}
          disabled={frozen}
          onChange={(e) => setName(e.target.value)}
          onBlur={() => {
            if (name.trim() && name.trim() !== twin.name) void run(() => serverApi.patchTwin({ name: name.trim() }));
          }}
        />
        <Button
          type="primary"
          loading={view.running}
          disabled={frozen || view.unread === 0}
          onClick={() => void run(serverApi.refreshTwin)}
        >
          {t("mindpool.twin.refresh", { count: view.unread })}
        </Button>
        <TwinSources disabled={frozen} onChanged={() => void run(serverApi.myTwin)} />
        <Button disabled={frozen} onClick={() => open({})}>
          {t("mindpool.twin.add")}
        </Button>
        {twin.refreshed_at ? (
          <Typography.Text type="secondary">
            {t("mindpool.twin.lastRun")} {dayjs.unix(twin.refreshed_at).format("MM-DD HH:mm")}
          </Typography.Text>
        ) : null}
      </Space>
      <Table<TwinItem>
        rowKey="id"
        size="small"
        dataSource={view.items}
        pagination={{ pageSize: 20 }}
        columns={[
          {
            title: t("mindpool.twin.kindLabel"),
            dataIndex: "kind",
            width: 120,
            render: (k: TwinKind) => <Tag color={k === "habit" ? "purple" : undefined}>{t(`mindpool.twin.kind.${k}`)}</Tag>,
          },
          { title: t("mindpool.twin.itemTitle"), dataIndex: "title", width: 220 },
          {
            title: t("mindpool.twin.content"),
            dataIndex: "content",
            render: (v: string) => (
              <Typography.Paragraph style={{ whiteSpace: "pre-wrap", margin: 0 }} ellipsis={{ rows: 3, expandable: true }}>
                {v}
              </Typography.Paragraph>
            ),
          },
          {
            title: t("mindpool.twin.on"),
            dataIndex: "enabled",
            width: 70,
            render: (on: boolean, i: TwinItem) => (
              <Switch
                size="small"
                checked={on}
                disabled={frozen}
                onChange={(enabled) => void run(() => serverApi.patchTwinItem(i.id, { enabled }))}
              />
            ),
          },
          {
            title: "",
            key: "act",
            width: 130,
            render: (_: unknown, i: TwinItem) =>
              frozen ? null : (
                <Space size={0}>
                  <Button size="small" type="link" onClick={() => open(i)}>
                    {t("mindpool.twin.edit")}
                  </Button>
                  <Popconfirm title={t("mindpool.twin.removeConfirm")} onConfirm={() => void run(() => serverApi.deleteTwinItem(i.id))}>
                    <Button size="small" type="link" danger>
                      {t("mindpool.twin.remove")}
                    </Button>
                  </Popconfirm>
                </Space>
              ),
          },
        ]}
      />
      {frozen ? null : (
        <Space direction="vertical" size={16} style={{ marginTop: 16, maxWidth: 860 }}>
          <div>
            <Space>
              <Switch
                checked={twin.on_my_computer}
                aria-label={t("mindpool.twin.onMyComputer")}
                onChange={(on_my_computer) => void run(() => serverApi.patchTwin({ on_my_computer }))}
              />
              {t("mindpool.twin.onMyComputer")}
            </Space>
            <div>
              <Typography.Text type="secondary">{t("mindpool.twin.onMyComputerHint")}</Typography.Text>
            </div>
          </div>
          <div>
            <Space wrap>
              <Button onClick={() => void run(() => serverApi.shareTwin(true))}>{t("mindpool.twin.share")}</Button>
              <Tag>{t(`mindpool.twin.shareState.${twin.share}`, { count: twin.shared_count })}</Tag>
              {twin.share === "requested" || twin.shared_count ? (
                <Button type="link" onClick={() => void run(() => serverApi.shareTwin(false))}>
                  {t("mindpool.twin.unshare")}
                </Button>
              ) : null}
            </Space>
            <div>
              <Typography.Text type="secondary">{t("mindpool.twin.shareHint")}</Typography.Text>
            </div>
          </div>
          <Alert type="info" message={about} />
          <Popconfirm title={t("mindpool.twin.deleteAllConfirm")} onConfirm={() => void run(serverApi.deleteTwin)}>
            <Button danger>{t("mindpool.twin.deleteAll")}</Button>
          </Popconfirm>
        </Space>
      )}
      <Modal
        open={!!editing}
        width={680}
        title={t(editing?.id ? "mindpool.twin.edit" : "mindpool.twin.add")}
        onCancel={() => setEditing(null)}
        onOk={() => void save()}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="kind" label={t("mindpool.twin.kindLabel")}>
            <Select options={KINDS.map((k) => ({ value: k, label: t(`mindpool.twin.kind.${k}`) }))} />
          </Form.Item>
          <Form.Item name="title" label={t("mindpool.twin.itemTitle")} rules={[{ required: true, max: 80 }]}>
            <Input />
          </Form.Item>
          <Form.Item name="content" label={t("mindpool.twin.content")} rules={[{ required: true, max: 8000 }]}>
            <Input.TextArea rows={8} />
          </Form.Item>
        </Form>
      </Modal>
    </>,
  );
}
