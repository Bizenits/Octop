/**
 * Admin: how personal mode works for people who connect it with their
 * company account. Company models only, through the gateway and a separate
 * quota, unless the admin grants own model keys; usage is always reported,
 * work records only when collection is on.
 */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Button, Form, Input, InputNumber, Select, Switch } from "antd";
import { serverApi, type PersonalPolicy, type PersonalPolicyView } from "../mindpool/api";
import "../i18n";

function modelKey(m: { provider: string; model: string }): string {
  return `${m.provider}\u0000${m.model}`;
}

export default function PersonalPolicyTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<PersonalPolicyView | null>(null);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();
  const upload = Form.useWatch("upload_records", form) as boolean | undefined;
  const allowAll = Form.useWatch("allow_own_keys", form) as boolean | undefined;

  const load = useCallback(async () => {
    try {
      const v = await serverApi.personalPolicy();
      setView(v);
      form.setFieldsValue({
        ...v.policy,
        models: v.policy.models.map(modelKey),
        ask_again: false,
      });
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  }, [form, message]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!view) return null;

  const save = async () => {
    const v = await form.validateFields();
    const byKey = new Map(view.available_models.map((m) => [modelKey(m), m]));
    const models = ((v.models as string[]) ?? [])
      .map((k) => byKey.get(k))
      .filter((m): m is NonNullable<typeof m> => !!m)
      .map((m) => ({ id: m.model, provider: m.provider, model: m.model, name: m.name ?? null }));
    const body: PersonalPolicy = {
      ...view.policy,
      models,
      default_model: v.default_model ?? "",
      daily_token_quota: v.daily_token_quota ?? 0,
      upload_records: !!v.upload_records,
      record_level: v.record_level ?? "summary",
      retention_days: v.retention_days ?? 365,
      notice_text: v.notice_text ?? "",
      notice_version: (view.policy.notice_version ?? 1) + (v.ask_again ? 1 : 0),
      allow_own_keys: !!v.allow_own_keys,
      own_key_users: (v.own_key_users as number[]) ?? [],
    };
    setSaving(true);
    try {
      const res = await serverApi.savePersonalPolicy(body);
      message.success(t("mindpool.admin.saved", { version: res.version }));
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const ids = view.resolved_models.map((m) => m.id);
  return (
    <Form form={form} layout="vertical" style={{ maxWidth: 640 }} data-testid="mindpool-personal-policy">
      <Alert type="info" showIcon style={{ marginBottom: 16 }} message={t("mindpool.personal.adminIntro")} />
      <Form.Item name="models" label={t("mindpool.admin.models")} extra={t("mindpool.admin.modelsHint")}>
        <Select
          mode="multiple"
          options={view.available_models.map((m) => ({
            value: modelKey(m),
            label: `${m.name || m.model}（${m.provider}）`,
          }))}
        />
      </Form.Item>
      <Form.Item name="default_model" label={t("mindpool.admin.defaultModel")}>
        <Select allowClear options={ids.map((id) => ({ value: id, label: id }))} />
      </Form.Item>
      <Form.Item
        name="daily_token_quota"
        label={t("mindpool.personal.quota")}
        extra={t("mindpool.personal.quotaHint")}
      >
        <InputNumber min={0} step={10000} style={{ width: 200 }} />
      </Form.Item>
      <Form.Item
        name="upload_records"
        label={t("mindpool.personal.upload")}
        extra={t("mindpool.personal.uploadHint")}
        valuePropName="checked"
      >
        <Switch />
      </Form.Item>
      {upload ? (
        <>
          <Form.Item name="record_level" label={t("mindpool.work.recordLevel")}>
            <Select
              options={["metadata", "summary", "full"].map((v) => ({
                value: v,
                label: t(`mindpool.work.record.${v}`),
              }))}
            />
          </Form.Item>
          <Form.Item name="retention_days" label={t("mindpool.admin.retention")} extra={t("mindpool.admin.retentionHint")}>
            <InputNumber min={0} max={3650} style={{ width: 200 }} />
          </Form.Item>
        </>
      ) : null}
      <Form.Item name="notice_text" label={t("mindpool.admin.notice")} extra={t("mindpool.personal.noticeHint")}>
        <Input.TextArea rows={4} />
      </Form.Item>
      <Form.Item name="ask_again" label={t("mindpool.admin.askAgain")} valuePropName="checked">
        <Switch />
      </Form.Item>
      <Form.Item
        name="allow_own_keys"
        label={t("mindpool.personal.allowAll")}
        extra={t("mindpool.personal.ownKeysHint")}
        valuePropName="checked"
      >
        <Switch />
      </Form.Item>
      {!allowAll ? (
        <Form.Item name="own_key_users" label={t("mindpool.personal.ownKeyUsers")}>
          <Select
            mode="multiple"
            placeholder={t("mindpool.personal.ownKeyNobody")}
            options={view.users.map((u) => ({ value: u.id, label: u.label }))}
          />
        </Form.Item>
      ) : null}
      <Button type="primary" loading={saving} onClick={() => void save()}>
        {t("mindpool.admin.save", { version: view.version + 1 })}
      </Button>
    </Form>
  );
}
