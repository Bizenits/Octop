/** Company server admin: the rules every model call is checked against. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Button, Form, Input, Modal, Popconfirm, Select, Space, Switch, Table, Typography } from "antd";
import { BUILTINS, LEVELS, complianceApi, errorText, type DlpHit, type DlpRule, type DlpView } from "./api";
import { LevelTag } from "./tags";
import "../i18n";

const splitWords = (text: string) =>
  Array.from(new Set(text.split(/[\n,，、]/).map((w) => w.trim()).filter(Boolean)));

export default function DlpRulesPanel({ readOnly }: { readOnly: boolean }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<DlpView | null>(null);
  const [rules, setRules] = useState<DlpRule[]>([]);
  const [enabled, setEnabled] = useState(true);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState<number | null>(null); // rules.length: a new one
  const [sample, setSample] = useState("");
  const [result, setResult] = useState<{ blocked: boolean; text: string; hits: DlpHit[] } | null>(null);
  const [form] = Form.useForm();
  const kind = Form.useWatch("kind", form);

  const load = useCallback(async () => {
    try {
      const v = await complianceApi.dlp();
      setView(v);
      setRules(v.settings?.rules ?? []);
      setEnabled(v.settings?.enabled ?? true);
      setDirty(false);
    } catch (err) {
      message.error(errorText(err));
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const change = (next: DlpRule[]) => {
    setRules(next);
    setDirty(true);
  };

  const open = (index: number) => {
    const r = rules[index];
    form.setFieldsValue({
      name: r?.name ?? "",
      level: r?.level ?? "remind",
      kind: r?.kind ?? "words",
      words: (r?.words ?? []).join("\n"),
      pattern: r?.pattern ?? "",
      builtin: r?.builtin ?? "mobile",
    });
    setEditing(index);
  };

  const keep = async () => {
    const v = await form.validateFields();
    const old = editing === null ? undefined : rules[editing];
    const rule: DlpRule = {
      id: old?.id ?? "",
      name: v.name.trim(),
      level: v.level,
      kind: v.kind,
      words: v.kind === "words" ? splitWords(v.words) : [],
      pattern: v.kind === "regex" ? v.pattern : "",
      builtin: v.kind === "builtin" ? v.builtin : null,
      enabled: old?.enabled ?? true,
    };
    change(old ? rules.map((r, i) => (i === editing ? rule : r)) : [...rules, rule]);
    setEditing(null);
  };

  const save = async () => {
    setSaving(true);
    try {
      await complianceApi.saveDlp({ enabled, rules });
      message.success(t("mindpool.compliance.dlp.saved"));
      await load();
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const tryOut = async () => {
    try {
      setResult(await complianceApi.testDlp(sample, { enabled, rules }));
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const what = (r: DlpRule) =>
    r.kind === "words"
      ? `${r.words.slice(0, 5).join("、")}${r.words.length > 5 ? t("mindpool.compliance.dlp.moreWords", { count: r.words.length }) : ""}`
      : r.kind === "regex"
        ? r.pattern
        : t(`mindpool.compliance.dlp.builtins.${r.builtin}`);

  if (!view) return null;
  return (
    <>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 860 }}>
        {t("mindpool.compliance.dlp.explain")}
      </Typography.Paragraph>
      {!view.ready ? (
        <Alert type="error" showIcon style={{ marginBottom: 12 }} message={t("mindpool.compliance.dlp.notReady")} description={view.error} />
      ) : !view.settings?.enabled ? (
        <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={t("mindpool.compliance.dlp.off")} />
      ) : view.example ? (
        <Alert type="info" showIcon style={{ marginBottom: 12 }} message={t("mindpool.compliance.dlp.example")} />
      ) : null}
      {readOnly ? null : (
        <Space style={{ marginBottom: 12 }} wrap>
          <Switch
            checked={enabled}
            onChange={(v) => {
              setEnabled(v);
              setDirty(true);
            }}
          />
          <span>{t("mindpool.compliance.dlp.enabled")}</span>
          <Button onClick={() => open(rules.length)}>{t("mindpool.compliance.dlp.add")}</Button>
          <Popconfirm title={t("mindpool.compliance.dlp.resetConfirm")} onConfirm={() => change(view.example_rules)}>
            <Button>{t("mindpool.compliance.dlp.reset")}</Button>
          </Popconfirm>
          <Button type="primary" loading={saving} disabled={!dirty} onClick={() => void save()}>
            {t("mindpool.dept.save")}
          </Button>
          {dirty ? <Typography.Text type="warning">{t("mindpool.compliance.dlp.unsaved")}</Typography.Text> : null}
        </Space>
      )}
      <Table<DlpRule & { index: number }>
        rowKey="index"
        size="small"
        pagination={false}
        dataSource={rules.map((r, index) => ({ ...r, index }))}
        columns={[
          { title: t("mindpool.compliance.dlp.rule"), dataIndex: "name", width: 180 },
          {
            title: t("mindpool.compliance.dlp.level"),
            dataIndex: "level",
            width: 100,
            render: (_: unknown, r) => <LevelTag level={r.level} />,
          },
          { title: t("mindpool.compliance.dlp.finds"), key: "what", render: (_: unknown, r) => what(r), ellipsis: true },
          {
            title: t("mindpool.log.fields.enabled"),
            dataIndex: "enabled",
            width: 80,
            render: (v: boolean, r) => (
              <Switch
                size="small"
                checked={v}
                disabled={readOnly}
                aria-label={r.name}
                onChange={(on) => change(rules.map((x, i) => (i === r.index ? { ...x, enabled: on } : x)))}
              />
            ),
          },
          ...(readOnly
            ? []
            : [
                {
                  title: "",
                  key: "act",
                  width: 140,
                  render: (_: unknown, r: DlpRule & { index: number }) => (
                    <Space>
                      <Button size="small" onClick={() => open(r.index)}>
                        {t("mindpool.dept.edit")}
                      </Button>
                      <Button size="small" danger onClick={() => change(rules.filter((_x, i) => i !== r.index))}>
                        {t("mindpool.alerts.remove")}
                      </Button>
                    </Space>
                  ),
                },
              ]),
        ]}
      />
      {readOnly ? null : (
        <div style={{ maxWidth: 860, marginTop: 24 }}>
          <Typography.Title level={5}>{t("mindpool.compliance.dlp.try")}</Typography.Title>
          <Input.TextArea
            rows={3}
            value={sample}
            placeholder={t("mindpool.compliance.dlp.tryHint")}
            onChange={(e) => setSample(e.target.value)}
          />
          <Button style={{ marginTop: 8 }} disabled={!sample.trim()} onClick={() => void tryOut()}>
            {t("mindpool.compliance.dlp.tryRun")}
          </Button>
          {result ? (
            <div style={{ marginTop: 12 }}>
              {result.hits.length ? (
                <Space wrap>
                  {result.hits.map((h) => (
                    <span key={h.rule}>
                      <LevelTag level={h.level} />
                      {h.rule} × {h.hits}
                    </span>
                  ))}
                </Space>
              ) : (
                t("mindpool.compliance.dlp.tryNone")
              )}
              <Typography.Paragraph style={{ marginTop: 8, whiteSpace: "pre-wrap" }}>
                {result.blocked
                  ? t("mindpool.compliance.dlp.tryBlocked")
                  : t("mindpool.compliance.dlp.trySent", { text: result.text })}
              </Typography.Paragraph>
            </div>
          ) : null}
        </div>
      )}
      <Modal
        open={editing !== null}
        title={t(editing === rules.length ? "mindpool.compliance.dlp.add" : "mindpool.compliance.dlp.editRule")}
        onCancel={() => setEditing(null)}
        onOk={() => void keep()}
        okText={t("mindpool.compliance.ok")}
      >
        <Form form={form} layout="vertical">
          <Form.Item
            name="name"
            label={t("mindpool.compliance.dlp.rule")}
            extra={t("mindpool.compliance.dlp.ruleHint")}
            rules={[
              { required: true, whitespace: true, max: 40, message: t("mindpool.compliance.dlp.needName") },
              {
                validator: (_, v) =>
                  rules.some((r, i) => i !== editing && r.name === String(v ?? "").trim())
                    ? Promise.reject(new Error(t("mindpool.compliance.dlp.sameName")))
                    : Promise.resolve(),
              },
            ]}
          >
            <Input />
          </Form.Item>
          <Form.Item name="level" label={t("mindpool.compliance.dlp.level")}>
            <Select options={LEVELS.map((v) => ({ value: v, label: t(`mindpool.compliance.levelLong.${v}`) }))} />
          </Form.Item>
          <Form.Item name="kind" label={t("mindpool.compliance.dlp.kind")}>
            <Select
              options={["words", "builtin", "regex"].map((v) => ({ value: v, label: t(`mindpool.compliance.dlp.kinds.${v}`) }))}
            />
          </Form.Item>
          {kind === "words" ? (
            <Form.Item
              name="words"
              label={t("mindpool.compliance.dlp.words")}
              extra={t("mindpool.compliance.dlp.wordsHint")}
              rules={[
                {
                  validator: (_, v) => {
                    const words = splitWords(String(v ?? ""));
                    return words.length && words.every((w) => w.length >= 2 && w.length <= 100)
                      ? Promise.resolve()
                      : Promise.reject(new Error(t("mindpool.compliance.dlp.needWords")));
                  },
                },
              ]}
            >
              <Input.TextArea rows={6} />
            </Form.Item>
          ) : null}
          {kind === "builtin" ? (
            <Form.Item name="builtin" label={t("mindpool.compliance.dlp.finds")}>
              <Select options={BUILTINS.map((v) => ({ value: v, label: t(`mindpool.compliance.dlp.builtins.${v}`) }))} />
            </Form.Item>
          ) : null}
          {kind === "regex" ? (
            <Form.Item
              name="pattern"
              label={t("mindpool.compliance.dlp.pattern")}
              extra={t("mindpool.compliance.dlp.patternHint")}
              rules={[{ required: true, max: 500, message: t("mindpool.compliance.dlp.needPattern") }]}
            >
              <Input style={{ fontFamily: "monospace" }} />
            </Form.Item>
          ) : null}
        </Form>
      </Modal>
    </>
  );
}
