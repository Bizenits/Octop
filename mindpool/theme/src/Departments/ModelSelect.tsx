/** Picks server models as `{id, provider, model, name}` policy entries. */
import { Select } from "antd";
import type { WorkPolicy } from "../mindpool/api";

type Entry = WorkPolicy["models"][number];
type Available = { provider: string; model: string; name?: string };

const keyOf = (m: { provider: string; model: string }) => `${m.provider}\u0000${m.model}`;

export default function ModelSelect({
  available,
  value = [],
  onChange,
}: {
  available: Available[];
  value?: Entry[];
  onChange: (v: Entry[]) => void;
}) {
  return (
    <Select
      mode="multiple"
      style={{ width: "100%" }}
      value={value.map(keyOf)}
      onChange={(keys: string[]) =>
        onChange(
          available
            .filter((m) => keys.includes(keyOf(m)))
            .map((m) => ({ id: m.model, provider: m.provider, model: m.model, name: m.name ?? null })),
        )
      }
      options={available.map((m) => ({ value: keyOf(m), label: `${m.name || m.model}（${m.provider}）` }))}
    />
  );
}
