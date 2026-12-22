/** Where work-record bodies are kept, and moving existing ones (batch 16, system admins). */
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Button, Form, Input, Popconfirm, Progress, Radio, Space, Typography } from "antd";
import { reliabilityApi, STORAGE_KINDS, type StorageSettings, type StorageView } from "./api";
import "../i18n";

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function StorageTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [form] = Form.useForm<StorageSettings>();
  const [view, setView] = useState<StorageView | null>(null);
  const [saving, setSaving] = useState(false);
  const timer = useRef<number | null>(null);
  const kind = Form.useWatch("kind", form) ?? view?.settings.kind ?? "db";

  const load = useCallback(async () => {
    try {
      const v = await reliabilityApi.storage();
      setView(v);
      return v;
    } catch (err) {
      message.error(errorText(err));
      return null;
    }
  }, [message]);

  useEffect(() => {
    void load().then((v) => {
      if (v) form.setFieldsValue({ ...v.settings, secret_key: "" });
    });
    return () => {
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, [load, form]);

  // While a move runs, look again every two seconds.
  useEffect(() => {
    if (!view?.migration.running) return;
    timer.current = window.setTimeout(() => void load(), 2000);
    return () => {
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, [view, load]);

  const save = async () => {
    const v = await form.validateFields();
    setSaving(true);
    try {
      await reliabilityApi.saveStorage(v);
      message.success(t("mindpool.reliability.saved"));
      const fresh = await load();
      if (fresh) form.setFieldsValue({ ...fresh.settings, secret_key: "" });
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const migrate = async (to: "store" | "db") => {
    try {
      await reliabilityApi.migrate(to);
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  if (!view) return null;
  const c = view.counts;
  const m = view.migration;
  const total = m.to === "db" ? c.outside + (m.moved ?? 0) : c.inside + (m.moved ?? 0);
  const saved = view.settings.kind;

  return (
    <div style={{ maxWidth: 680 }}>
      <Typography.Title level={5}>{t("mindpool.reliability.storageTitle")}</Typography.Title>
      <Typography.Paragraph type="secondary">{t("mindpool.reliability.storageIntro")}</Typography.Paragraph>
      <Form form={form} layout="vertical">
        <Form.Item name="kind" label={t("mindpool.reliability.kind")}>
          <Radio.Group>
            {STORAGE_KINDS.map((k) => (
              <Radio.Button key={k} value={k}>
                {t(`mindpool.reliability.kinds.${k}`)}
              </Radio.Button>
            ))}
          </Radio.Group>
        </Form.Item>
        {kind === "files" ? (
          <Form.Item
            name="directory"
            label={t("mindpool.reliability.directory")}
            extra={t("mindpool.reliability.directoryHint")}
            rules={[{ required: true }]}
          >
            <Input placeholder="/data/mindpool/bodies" />
          </Form.Item>
        ) : null}
        {kind === "s3" ? (
          <>
            <Form.Item
              name="endpoint"
              label={t("mindpool.reliability.endpoint")}
              extra={t("mindpool.reliability.endpointHint")}
              rules={[{ required: true }]}
            >
              <Input placeholder="https://" />
            </Form.Item>
            <Space size={12} style={{ display: "flex" }}>
              <Form.Item name="bucket" label={t("mindpool.reliability.bucket")} rules={[{ required: true }]}>
                <Input style={{ width: 240 }} />
              </Form.Item>
              <Form.Item name="region" label={t("mindpool.reliability.region")}>
                <Input style={{ width: 200 }} placeholder="us-east-1" />
              </Form.Item>
            </Space>
            <Form.Item name="access_key" label={t("mindpool.reliability.accessKey")} rules={[{ required: true }]}>
              <Input autoComplete="off" />
            </Form.Item>
            <Form.Item name="secret_key" label={t("mindpool.reliability.secretKey")}>
              <Input.Password
                autoComplete="new-password"
                placeholder={view.settings.has_secret ? t("mindpool.reliability.secretKeep") : ""}
              />
            </Form.Item>
            <Form.Item name="prefix" label={t("mindpool.reliability.prefix")} extra={t("mindpool.reliability.prefixHint")}>
              <Input style={{ width: 240 }} />
            </Form.Item>
          </>
        ) : null}
        <Button type="primary" loading={saving} onClick={() => void save()}>
          {t("mindpool.reliability.save")}
        </Button>
      </Form>

      <Typography.Paragraph style={{ marginTop: 24 }}>
        {t("mindpool.reliability.counts", { ...c })}
      </Typography.Paragraph>
      {m.running || m.moved !== undefined ? (
        <Alert
          style={{ marginBottom: 12 }}
          type={m.running ? "info" : m.failed ? "warning" : "success"}
          message={t(m.running ? "mindpool.reliability.moving" : "mindpool.reliability.moved", {
            moved: m.moved ?? 0,
            failed: m.failed ?? 0,
          })}
          description={
            <>
              {m.running && total > 0 ? <Progress percent={Math.round(((m.moved ?? 0) * 100) / total)} /> : null}
              {m.error ? t("mindpool.reliability.lastError", { error: m.error }) : null}
            </>
          }
        />
      ) : null}
      <Space>
        <Popconfirm
          title={t("mindpool.reliability.moveOutConfirm", { n: c.inside })}
          onConfirm={() => void migrate("store")}
          disabled={saved === "db" || !c.inside || m.running}
        >
          <Button disabled={saved === "db" || !c.inside || m.running}>{t("mindpool.reliability.moveOut")}</Button>
        </Popconfirm>
        <Popconfirm
          title={t("mindpool.reliability.moveBackConfirm", { n: c.outside })}
          onConfirm={() => void migrate("db")}
          disabled={!c.outside || m.running}
        >
          <Button disabled={!c.outside || m.running}>{t("mindpool.reliability.moveBack")}</Button>
        </Popconfirm>
      </Space>
    </div>
  );
}
