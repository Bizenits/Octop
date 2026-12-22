/** Company server admin: Feishu and internal document servers feeding a knowledge base. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Checkbox, Drawer, Form, Input, InputNumber, Modal, Select, Space, Switch, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { collabApi, SOURCE_KINDS, type DocSource, type SourceBody } from "./api";
import "../i18n";

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));
const EMPTY: SourceBody = {
  name: "",
  kind: "feishu_folder",
  kb_id: "",
  enabled: true,
  interval_hours: 24,
  folder_token: "",
  space_id: "",
  tasklist_guid: "",
  app_id: "",
  app_secret: "",
  url: "",
  username: "",
  password: "",
  prefix: "",
};
const STATUS_COLOR = { ok: "green", partial: "orange", failed: "red", "": "default" } as const;

export default function DocSourcesTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [data, setData] = useState<Awaited<ReturnType<typeof collabApi.sources>> | null>(null);
  const [edit, setEdit] = useState<{ id: string; body: SourceBody; source?: DocSource } | null>(null);
  const [removing, setRemoving] = useState<DocSource | null>(null);
  const [removeDocs, setRemoveDocs] = useState(false);
  const load = useCallback(async () => {
    try {
      setData(await collabApi.sources());
    } catch (err) {
      message.error(errorText(err));
    }
  }, [message]);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    if (!data?.items.some((s) => s.running)) return;
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [data, load]);

  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
      await load();
      return true;
    } catch (err) {
      message.error(errorText(err));
      return false;
    }
  };
  if (!data) return null;
  const set = (patch: Partial<SourceBody>) => edit && setEdit({ ...edit, body: { ...edit.body, ...patch } });
  const feishu = edit?.body.kind !== "webdav";

  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Paragraph type="secondary">{t("mindpool.collab.sourcesExplain")}</Typography.Paragraph>
      <Button type="primary" disabled={!data.bases.length} onClick={() => setEdit({ id: "", body: { ...EMPTY, kb_id: data.bases[0]?.id ?? "" } })}>
        {t("mindpool.collab.addSource")}
      </Button>
      {!data.bases.length ? <Typography.Text type="warning">{t("mindpool.collab.noBases")}</Typography.Text> : null}
      <Table<DocSource>
        size="small"
        rowKey="id"
        pagination={false}
        dataSource={data.items}
        columns={[
          { title: t("mindpool.collab.sourceName"), dataIndex: "name", width: 150 },
          { title: t("mindpool.collab.sourceKind"), dataIndex: "kind", width: 120, render: (k: string) => t(`mindpool.collab.kinds.${k}`) },
          { title: t("mindpool.collab.base"), dataIndex: "kb_name", width: 120 },
          { title: t("mindpool.collab.documents"), dataIndex: "documents", width: 70 },
          {
            title: t("mindpool.collab.lastSync"),
            key: "last",
            render: (_: unknown, s: DocSource) =>
              s.running ? (
                <Tag color="blue">{t("mindpool.collab.syncing")}</Tag>
              ) : s.last_run_at ? (
                <Space size={4} wrap>
                  <Tag color={STATUS_COLOR[s.last_status]}>{dayjs.unix(s.last_run_at).format("MM-DD HH:mm")}</Tag>
                  <Typography.Text type="secondary">
                    {t("mindpool.collab.counts", {
                      added: s.last_counts.added ?? 0,
                      updated: s.last_counts.updated ?? 0,
                      removed: s.last_counts.removed ?? 0,
                    })}
                  </Typography.Text>
                  {s.last_error ? <Typography.Text type="danger">{s.last_error}</Typography.Text> : null}
                </Space>
              ) : (
                "—"
              ),
          },
          {
            title: "",
            key: "act",
            width: 220,
            render: (_: unknown, s: DocSource) => (
              <Space size={4}>
                <Button size="small" disabled={s.running} onClick={() => void act(() => collabApi.syncSource(s.id))}>
                  {t("mindpool.collab.syncNow")}
                </Button>
                <Button size="small" onClick={() => setEdit({ id: s.id, body: { ...EMPTY, ...s, app_secret: "", password: "" }, source: s })}>
                  {t("mindpool.collab.edit")}
                </Button>
                <Button
                  size="small"
                  danger
                  type="link"
                  onClick={() => {
                    setRemoveDocs(false);
                    setRemoving(s);
                  }}
                >
                  {t("mindpool.collab.delete")}
                </Button>
              </Space>
            ),
          },
        ]}
      />
      <Drawer
        width={600}
        open={!!edit}
        onClose={() => setEdit(null)}
        title={edit?.id ? t("mindpool.collab.edit") : t("mindpool.collab.addSource")}
        extra={
          <Button
            type="primary"
            disabled={!edit?.body.name || !edit?.body.kb_id}
            onClick={() =>
              edit &&
              void act(() => (edit.id ? collabApi.saveSource(edit.id, edit.body) : collabApi.addSource(edit.body))).then(
                (ok) => ok && setEdit(null),
              )
            }
          >
            {t("mindpool.collab.save")}
          </Button>
        }
      >
        {edit ? (
          <Form layout="vertical">
            <Form.Item label={t("mindpool.collab.sourceName")}>
              <Input value={edit.body.name} onChange={(e) => set({ name: e.target.value })} />
            </Form.Item>
            <Form.Item label={t("mindpool.collab.sourceKind")} extra={t(`mindpool.collab.kindHints.${edit.body.kind}`)}>
              <Select
                value={edit.body.kind}
                onChange={(kind) => set({ kind })}
                options={SOURCE_KINDS.map((k) => ({ value: k, label: t(`mindpool.collab.kinds.${k}`) }))}
              />
            </Form.Item>
            {edit.body.kind === "feishu_folder" ? (
              <Form.Item label={t("mindpool.collab.folderToken")}>
                <Input value={edit.body.folder_token} onChange={(e) => set({ folder_token: e.target.value })} />
              </Form.Item>
            ) : null}
            {edit.body.kind === "feishu_wiki" ? (
              <Form.Item label={t("mindpool.collab.spaceId")}>
                <Input value={edit.body.space_id} onChange={(e) => set({ space_id: e.target.value })} />
              </Form.Item>
            ) : null}
            {edit.body.kind === "feishu_tasks" ? (
              <Form.Item label={t("mindpool.collab.tasklist")}>
                <Input value={edit.body.tasklist_guid} onChange={(e) => set({ tasklist_guid: e.target.value })} />
              </Form.Item>
            ) : null}
            {feishu ? (
              <Form.Item label={t("mindpool.collab.app")} extra={t("mindpool.collab.appHint")}>
                <Space.Compact style={{ width: "100%" }}>
                  <Input value={edit.body.app_id} placeholder="App ID" onChange={(e) => set({ app_id: e.target.value })} />
                  <Input.Password
                    value={edit.body.app_secret}
                    placeholder={edit.source?.has_secret ? t("mindpool.org.secretKept") : "App Secret"}
                    onChange={(e) => set({ app_secret: e.target.value })}
                  />
                </Space.Compact>
              </Form.Item>
            ) : (
              <>
                <Form.Item label={t("mindpool.collab.davUrl")} extra={t("mindpool.collab.davHint")}>
                  <Input value={edit.body.url} placeholder="https://docs.corp/remote.php/dav/files/kb/" onChange={(e) => set({ url: e.target.value })} />
                </Form.Item>
                <Form.Item label={t("mindpool.collab.account")}>
                  <Space.Compact style={{ width: "100%" }}>
                    <Input value={edit.body.username} onChange={(e) => set({ username: e.target.value })} />
                    <Input.Password
                      value={edit.body.password}
                      placeholder={edit.source?.has_password ? t("mindpool.org.secretKept") : ""}
                      onChange={(e) => set({ password: e.target.value })}
                    />
                  </Space.Compact>
                </Form.Item>
              </>
            )}
            <Form.Item label={t("mindpool.collab.base")} extra={t("mindpool.collab.baseHint")}>
              <Select value={edit.body.kb_id} onChange={(kb_id) => set({ kb_id })} options={data.bases.map((b) => ({ value: b.id, label: b.name }))} />
            </Form.Item>
            <Form.Item label={t("mindpool.collab.prefix")}>
              <Input value={edit.body.prefix} onChange={(e) => set({ prefix: e.target.value })} />
            </Form.Item>
            <Form.Item label={t("mindpool.collab.interval")}>
              <InputNumber
                min={1}
                max={168}
                value={edit.body.interval_hours}
                addonAfter={t("mindpool.collab.hours")}
                onChange={(v) => typeof v === "number" && set({ interval_hours: v })}
              />
            </Form.Item>
            <Form.Item>
              <Space>
                <Switch checked={edit.body.enabled} onChange={(enabled) => set({ enabled })} />
                {t("mindpool.collab.autoSync")}
              </Space>
            </Form.Item>
          </Form>
        ) : null}
      </Drawer>
      <Modal
        open={!!removing}
        title={removing?.name}
        okButtonProps={{ danger: true }}
        okText={t("mindpool.collab.delete")}
        onCancel={() => setRemoving(null)}
        onOk={() =>
          removing && void act(() => collabApi.deleteSource(removing.id, removeDocs)).then(() => setRemoving(null))
        }
      >
        <Checkbox checked={removeDocs} onChange={(e) => setRemoveDocs(e.target.checked)}>
          {t("mindpool.collab.removeDocs", { n: removing?.documents ?? 0 })}
        </Checkbox>
      </Modal>
    </Space>
  );
}
