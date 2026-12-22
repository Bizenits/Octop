/** Fallback channels for each chosen model, inside the company work policy form. */
import { useTranslation } from "react-i18next";
import { Form, Select, Typography } from "antd";
import "../i18n";

export interface ModelOption {
  provider: string;
  model: string;
  name?: string;
}

export const fallbackKey = (m: { provider: string; model: string }) => `${m.provider}\u0000${m.model}`;

/** Form value: chosen model key -> its fallback keys. */
export type FallbackForm = Record<string, string[]>;

export function fallbacksToForm(models: { provider: string; model: string; fallbacks?: { provider: string; model: string }[] }[]): FallbackForm {
  return Object.fromEntries(models.map((m) => [fallbackKey(m), (m.fallbacks ?? []).map(fallbackKey)]));
}

/** The fallbacks of one chosen model: no itself, no unknown models, no repeats, at most 3. */
export function fallbacksFromForm(
  key: string,
  form: FallbackForm | undefined,
  available: ModelOption[],
): { provider: string; model: string }[] {
  const byKey = new Map(available.map((m) => [fallbackKey(m), m]));
  const seen = new Set<string>();
  const out: { provider: string; model: string }[] = [];
  for (const k of form?.[key] ?? []) {
    const m = byKey.get(k);
    if (!m || k === key || seen.has(k)) continue;
    seen.add(k);
    out.push({ provider: m.provider, model: m.model });
    if (out.length === 3) break;
  }
  return out;
}

export function FallbackFields({ available }: { available: ModelOption[] }) {
  const { t } = useTranslation();
  const form = Form.useFormInstance();
  const chosen = (Form.useWatch("models", form) as string[] | undefined) ?? [];
  const byKey = new Map(available.map((m) => [fallbackKey(m), m]));
  const label = (m: ModelOption) => `${m.name || m.model}（${m.provider}）`;
  if (!chosen.length) return null;
  return (
    <Form.Item label={t("mindpool.fallback.title")} extra={t("mindpool.fallback.hint")}>
      {chosen.map((k) => {
        const m = byKey.get(k);
        if (!m) return null;
        return (
          <div key={k} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8 }}>
            <Typography.Text style={{ width: 220, flex: "none" }} ellipsis>
              {label(m)}
            </Typography.Text>
            <Form.Item name={["fallbacks", k]} noStyle>
              <Select
                mode="multiple"
                maxCount={3}
                allowClear
                style={{ flex: 1 }}
                placeholder={t("mindpool.fallback.none")}
                options={available.filter((o) => fallbackKey(o) !== k).map((o) => ({ value: fallbackKey(o), label: label(o) }))}
              />
            </Form.Item>
          </div>
        );
      })}
    </Form.Item>
  );
}
