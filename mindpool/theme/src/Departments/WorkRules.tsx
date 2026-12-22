/** Work policy fields for the auto model, allowed connectors and dangerous commands. */
import { useTranslation } from "react-i18next";
import { Form, Input, InputNumber, Radio, Select, Switch, Typography } from "antd";
import type { CommandGuard, ConnectorKind, WorkPolicy } from "../mindpool/api";
import "../i18n";

/** One rule per line: `pattern # note`. The note starts at the last " # ". */
export function parseRules(text: string): { pattern: string; description: string }[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const i = line.lastIndexOf(" # ");
      return i < 0
        ? { pattern: line, description: "" }
        : { pattern: line.slice(0, i).trim(), description: line.slice(i + 3).trim() };
    })
    .filter((r) => r.pattern);
}

export function workRulesToForm(p: WorkPolicy): Record<string, unknown> {
  return {
    auto_enabled: !!p.auto_model?.enabled,
    auto_text: p.auto_model?.text_model || undefined,
    auto_vision: p.auto_model?.vision_model || undefined,
    auto_long: p.auto_model?.long_model || undefined,
    auto_long_chars: p.auto_model?.long_chars ?? 60000,
    connector_access: p.connector_access ?? "all",
    connectors: p.connectors ?? [],
    command_guard: p.command_guard ?? "warn",
    command_rules: (p.command_rules ?? [])
      .map((r) => (r.description ? `${r.pattern} # ${r.description}` : r.pattern))
      .join("\n"),
  };
}

export function workRulesFromForm(v: Record<string, unknown>): Partial<WorkPolicy> {
  const text = (k: string) => (typeof v[k] === "string" ? (v[k] as string) : "");
  return {
    auto_model: {
      enabled: !!v.auto_enabled,
      text_model: text("auto_text"),
      vision_model: text("auto_vision"),
      long_model: text("auto_long"),
      long_chars: (v.auto_long_chars as number | undefined) ?? 60000,
    },
    connector_access: v.connector_access === "listed" ? "listed" : "all",
    connectors: (v.connectors as string[] | undefined) ?? [],
    command_guard: (v.command_guard as CommandGuard | undefined) ?? "warn",
    command_rules: parseRules(text("command_rules")),
  };
}

export function WorkRulesFields({ modelIds, connectors }: { modelIds: string[]; connectors: ConnectorKind[] }) {
  const { t } = useTranslation();
  const form = Form.useFormInstance();
  // preserve: hidden fields keep their value while their switch is off.
  const auto = Form.useWatch("auto_enabled", { form, preserve: true }) as boolean | undefined;
  const access = Form.useWatch("connector_access", { form, preserve: true }) as string | undefined;
  const ids = modelIds.map((id) => ({ value: id, label: id }));
  const model = (name: string, label: string) => (
    <Form.Item name={name} label={t(`mindpool.rules.${label}`)}>
      <Select allowClear options={ids} placeholder={label === "text" ? modelIds[0] : t("mindpool.rules.sameAsText")} />
    </Form.Item>
  );
  return (
    <>
      <Typography.Title level={5}>{t("mindpool.rules.autoTitle")}</Typography.Title>
      <Form.Item
        name="auto_enabled"
        label={t("mindpool.rules.autoOn")}
        extra={t("mindpool.rules.autoHint")}
        valuePropName="checked"
      >
        <Switch />
      </Form.Item>
      <div hidden={!auto}>
        {model("auto_text", "text")}
        {model("auto_vision", "vision")}
        {model("auto_long", "long")}
        <Form.Item name="auto_long_chars" label={t("mindpool.rules.longChars")}>
          <InputNumber min={1000} max={10000000} step={10000} style={{ width: 200 }} />
        </Form.Item>
      </div>
      <Form.Item
        name="connector_access"
        label={t("mindpool.rules.connectors")}
        extra={t("mindpool.rules.connectorsHint")}
      >
        <Radio.Group
          options={["all", "listed"].map((v) => ({ value: v, label: t(`mindpool.rules.${v}`) }))}
        />
      </Form.Item>
      <Form.Item name="connectors" hidden={access !== "listed"}>
        <Select
          mode="multiple"
          optionFilterProp="label"
          options={connectors.map((c) => ({ value: c.kind, label: c.label }))}
        />
      </Form.Item>
      <Form.Item name="command_guard" label={t("mindpool.rules.guard")} extra={t("mindpool.rules.guardHint")}>
        <Select
          options={(["warn", "require_approval", "block"] as const).map((v) => ({
            value: v,
            label: t(`mindpool.rules.guardOptions.${v}`),
          }))}
        />
      </Form.Item>
      <Form.Item
        name="command_rules"
        label={t("mindpool.rules.commands")}
        extra={t("mindpool.rules.commandsHint")}
      >
        <Input.TextArea rows={3} style={{ fontFamily: "monospace" }} />
      </Form.Item>
    </>
  );
}
