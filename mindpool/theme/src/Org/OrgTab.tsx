/** System admin: sync departments and people from the company directory, and handle leavers. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  Alert,
  App,
  Button,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Radio,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
  Upload,
} from "antd";
import dayjs from "dayjs";
import { orgApi, parseOrgFile, SOURCES, type Leaver, type OrgRun, type OrgSettings, type OrgView } from "./api";
import "../i18n";

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));
const RUN_COLOR = { ok: "green", held: "gold", failed: "red", running: "blue" } as const;

function RunSummary({ run }: { run: OrgRun }) {
  const { t } = useTranslation();
  const s = run.summary;
  if (run.status === "failed") return <Typography.Text type="danger">{run.error}</Typography.Text>;
  return (
    <Space direction="vertical" size={2}>
      <span>
        {t("mindpool.org.summary", {
          departments: s.departments ?? 0,
          people: s.people ?? 0,
          matched: s.matched ?? 0,
          unmatched: s.unmatched ?? 0,
        })}
      </span>
      {s.create_count ? <span>{t("mindpool.org.creates", { count: s.create_count })}</span> : null}
      {s.rename_groups?.length ? <span>{t("mindpool.org.renames", { names: s.rename_groups.join("；") })}</span> : null}
      {s.leavers ? <span>{t("mindpool.org.leaversFound", { count: s.leavers })}</span> : null}
      {s.leaver_names?.length ? <Typography.Text type="secondary">{s.leaver_names.join("、")}</Typography.Text> : null}
      {s.unmatched_sample?.length ? (
        <Typography.Text type="secondary">
          {t("mindpool.org.unmatched", { names: s.unmatched_sample.join("、") })}
        </Typography.Text>
      ) : null}
      {s.held ? <Typography.Text type="warning">{s.held}</Typography.Text> : null}
    </Space>
  );
}

export default function OrgTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<OrgView | null>(null);
  const [form] = Form.useForm<OrgSettings>();
  const [leavers, setLeavers] = useState<Leaver[]>([]);
  const [people, setPeople] = useState<{ id: number; label: string }[]>([]);
  const [handing, setHanding] = useState<Leaver | null>(null);
  const [successor, setSuccessor] = useState<number | undefined>();
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<OrgRun | null>(null);
  const source = Form.useWatch("source", form);

  const run = useCallback(
    async (work: () => Promise<void>) => {
      setBusy(true);
      try {
        await work();
      } catch (err) {
        message.error(errorText(err));
      } finally {
        setBusy(false);
      }
    },
    [message],
  );
  const load = useCallback(
    () =>
      run(async () => {
        const v = await orgApi.view();
        setView(v);
        form.setFieldsValue({ ...v.settings, app: { app_id: v.settings.app.app_id, app_secret: "" } });
        const l = await orgApi.leavers();
        setLeavers(l.leavers);
        setPeople(l.people);
      }),
    [form, run],
  );
  useEffect(() => {
    void load();
  }, [load]);

  const save = () =>
    run(async () => {
      const values = await form.validateFields();
      await orgApi.save({ ...view!.settings, ...values, ldap: { ...view!.settings.ldap, ...values.ldap } });
      message.success(t("mindpool.org.saved"));
      await load();
    });
  const syncNow = (dry: boolean) =>
    run(async () => {
      const r = await orgApi.run(dry);
      if (dry) setPreview(r);
      else if (r.status === "failed") message.error(r.error);
      else message.success(t("mindpool.org.done"));
      await load();
    });
  const upload = (file: File) =>
    run(async () => {
      const parsed = parseOrgFile(file.name, await file.text());
      const n = await orgApi.upload(parsed);
      message.success(t("mindpool.org.uploaded", n));
      await load();
    });
  const offboard = () =>
    run(async () => {
      if (!handing) return;
      await orgApi.offboard(handing.user_id, successor ?? 0);
      message.success(t("mindpool.org.offboarded", { name: handing.user_label }));
      setHanding(null);
      await load();
    });

  if (!view) return null;
  const pending = leavers.filter((l) => l.status === "pending");
  return (
    <>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 900 }}>
        {t("mindpool.org.explain")}
      </Typography.Paragraph>
      <Form form={form} layout="vertical" style={{ maxWidth: 720 }}>
        <Form.Item name="source" label={t("mindpool.org.source")}>
          <Radio.Group
            options={SOURCES.map((s) => ({ value: s, label: t(`mindpool.org.sources.${s}`) }))}
            optionType="button"
          />
        </Form.Item>
        {source === "file" ? (
          <Form.Item label={t("mindpool.org.file")} extra={t("mindpool.org.fileHint")}>
            <Space>
              <Upload
                accept=".csv,.json"
                showUploadList={false}
                beforeUpload={(f) => {
                  void upload(f);
                  return false;
                }}
              >
                <Button>{t("mindpool.org.chooseFile")}</Button>
              </Upload>
              {view.uploaded ? (
                <Typography.Text type="secondary">{t("mindpool.org.uploadedNow", view.uploaded)}</Typography.Text>
              ) : null}
            </Space>
          </Form.Item>
        ) : null}
        {source === "ldap" ? (
          <>
            <Alert type="info" showIcon style={{ marginBottom: 12 }} message={t("mindpool.org.ldapUsesLogin")} />
            <Form.Item name={["ldap", "user_base_dn"]} label={t("mindpool.org.baseDn")}>
              <Input placeholder={t("mindpool.org.baseDnHint")} />
            </Form.Item>
            <Form.Item name={["ldap", "user_filter"]} label={t("mindpool.org.filter")}>
              <Input />
            </Form.Item>
            <Form.Item name={["ldap", "department_attribute"]} label={t("mindpool.org.deptAttr")} extra={t("mindpool.org.deptAttrHint")}>
              <Input />
            </Form.Item>
          </>
        ) : null}
        {source && source !== "file" && source !== "ldap" ? (
          <>
            <Alert type="info" showIcon style={{ marginBottom: 12 }} message={t("mindpool.org.appHint")} />
            <Form.Item name={["app", "app_id"]} label={t(`mindpool.org.appId.${source}`)}>
              <Input />
            </Form.Item>
            <Form.Item
              name={["app", "app_secret"]}
              label={t("mindpool.org.appSecret")}
              extra={view.settings.app.has_secret ? t("mindpool.org.secretKept") : undefined}
            >
              <Input.Password autoComplete="new-password" />
            </Form.Item>
          </>
        ) : null}
        <Form.Item name="group_prefix" label={t("mindpool.org.prefix")} extra={t("mindpool.org.prefixHint")}>
          <Input style={{ width: 240 }} />
        </Form.Item>
        <Form.Item name="leavers" label={t("mindpool.org.leaversMode")}>
          <Radio.Group>
            <Radio value="list">{t("mindpool.org.leaversList")}</Radio>
            <Radio value="handle">{t("mindpool.org.leaversHandle")}</Radio>
          </Radio.Group>
        </Form.Item>
        <Form.Item name="max_leaver_percent" label={t("mindpool.org.guard")} extra={t("mindpool.org.guardHint")}>
          <InputNumber min={1} max={100} addonAfter="%" />
        </Form.Item>
        <Space wrap>
          <Form.Item name="enabled" valuePropName="checked" noStyle>
            <Switch />
          </Form.Item>
          <span>{t("mindpool.org.schedule")}</span>
          <Form.Item name="interval_hours" noStyle>
            <InputNumber min={1} max={168} addonAfter={t("mindpool.org.hours")} />
          </Form.Item>
        </Space>
        <div style={{ marginTop: 16 }}>
          <Space>
            <Button type="primary" loading={busy} onClick={() => void save()}>
              {t("mindpool.dept.save")}
            </Button>
            <Button loading={busy} onClick={() => void syncNow(true)}>
              {t("mindpool.org.preview")}
            </Button>
            <Popconfirm title={t("mindpool.org.syncConfirm")} onConfirm={() => void syncNow(false)}>
              <Button loading={busy}>{t("mindpool.org.syncNow")}</Button>
            </Popconfirm>
          </Space>
        </div>
      </Form>

      {preview ? (
        <Alert
          style={{ marginTop: 16, maxWidth: 900 }}
          type={preview.status === "failed" ? "error" : "info"}
          closable
          onClose={() => setPreview(null)}
          message={t("mindpool.org.previewTitle")}
          description={<RunSummary run={preview} />}
        />
      ) : null}

      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.org.leaversTitle")} {pending.length ? <Tag color="orange">{pending.length}</Tag> : null}
      </Typography.Title>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 900 }}>
        {t("mindpool.org.leaversExplain")}
      </Typography.Paragraph>
      <Table<Leaver>
        rowKey="user_id"
        size="small"
        dataSource={leavers}
        locale={{ emptyText: t("mindpool.org.noLeavers") }}
        pagination={{ pageSize: 10 }}
        columns={[
          { title: t("mindpool.admin.user"), dataIndex: "user_label" },
          { title: t("mindpool.org.reason"), dataIndex: "reason" },
          { title: t("mindpool.org.foundAt"), dataIndex: "found_at", render: (v: number) => dayjs.unix(v).format("YYYY-MM-DD HH:mm") },
          {
            title: t("mindpool.org.state"),
            key: "status",
            render: (_: unknown, l) =>
              l.status === "done" ? (
                <Space direction="vertical" size={0}>
                  <Tag color="green">{t("mindpool.org.status.done")}</Tag>
                  <Typography.Text type="secondary">
                    {t("mindpool.org.doneSummary", {
                      devices: l.summary.devices ?? 0,
                      twin: t(`mindpool.org.twin.${(l.summary.twin ?? "none").split(":")[0]}`),
                      successor: l.successor_label || "—",
                    })}
                  </Typography.Text>
                </Space>
              ) : (
                <Tag color={l.status === "kept" ? "default" : "orange"}>{t(`mindpool.org.status.${l.status}`)}</Tag>
              ),
          },
          {
            title: "",
            key: "act",
            render: (_: unknown, l) =>
              l.status === "pending" ? (
                <Space>
                  <Button
                    size="small"
                    type="primary"
                    onClick={() => {
                      setHanding(l);
                      setSuccessor(undefined);
                    }}
                  >
                    {t("mindpool.org.offboard")}
                  </Button>
                  <Popconfirm title={t("mindpool.org.keepConfirm")} onConfirm={() => void run(async () => {
                    await orgApi.keep(l.user_id);
                    await load();
                  })}>
                    <Button size="small">{t("mindpool.org.keep")}</Button>
                  </Popconfirm>
                </Space>
              ) : null,
          },
        ]}
      />

      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.org.runs")}
      </Typography.Title>
      <Table<OrgRun>
        rowKey="id"
        size="small"
        dataSource={view.runs}
        locale={{ emptyText: t("mindpool.org.noRuns") }}
        pagination={{ pageSize: 10 }}
        columns={[
          { title: t("mindpool.records.time"), dataIndex: "started_at", render: (v: number) => dayjs.unix(v).format("MM-DD HH:mm") },
          { title: t("mindpool.org.source"), dataIndex: "source", render: (v: string) => t(`mindpool.org.sources.${v}`) },
          {
            title: t("mindpool.org.state"),
            key: "status",
            render: (_: unknown, r) => (
              <>
                <Tag color={RUN_COLOR[r.status]}>{t(`mindpool.org.runStatus.${r.status}`)}</Tag>
                {r.dry_run ? <Tag>{t("mindpool.org.previewTag")}</Tag> : null}
              </>
            ),
          },
          { title: "", key: "summary", render: (_: unknown, r) => <RunSummary run={r} /> },
        ]}
      />

      <Modal
        open={!!handing}
        title={`${t("mindpool.org.offboard")} · ${handing?.user_label ?? ""}`}
        okText={t("mindpool.org.offboard")}
        okButtonProps={{ danger: true, loading: busy }}
        onCancel={() => setHanding(null)}
        onOk={() => void offboard()}
      >
        <Descriptions column={1} size="small" items={[
          { key: "1", label: t("mindpool.org.step1"), children: t("mindpool.org.step1Text") },
          { key: "2", label: t("mindpool.org.step2"), children: t("mindpool.org.step2Text") },
          { key: "3", label: t("mindpool.org.step3"), children: t("mindpool.org.step3Text") },
        ]} />
        <Typography.Paragraph type="secondary" style={{ marginTop: 12 }}>
          {t("mindpool.org.recordsStay")}
        </Typography.Paragraph>
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          style={{ width: "100%" }}
          placeholder={t("mindpool.twin.successor")}
          value={successor}
          onChange={setSuccessor}
          options={people.filter((u) => u.id !== handing?.user_id).map((u) => ({ value: u.id, label: u.label }))}
        />
      </Modal>
    </>
  );
}
