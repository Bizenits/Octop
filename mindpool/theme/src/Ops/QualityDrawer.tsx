/** Pilot stage and evaluation set of one catalog item (batch 14). */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Collapse, Drawer, Empty, Input, Select, Space, Tag, Typography } from "antd";
import dayjs from "dayjs";
import type { CatalogKind } from "../mindpool/api";
import { opsApi, passRate, splitWords, type EvalCase, type ItemQuality } from "./api";
import "../i18n";

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));

interface Draft {
  question: string;
  include: string;
  exclude: string;
}

const toDraft = (c: EvalCase): Draft => ({
  question: c.question,
  include: c.must_include.join("，"),
  exclude: c.must_not.join("，"),
});

export default function QualityDrawer({
  item,
  groups,
  onClose,
}: {
  item: { kind: CatalogKind; ref_id: string; name: string } | null;
  groups: { id: string; name: string }[];
  onClose: (changed: boolean) => void;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [q, setQ] = useState<ItemQuality | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [pilot, setPilot] = useState<string[]>([]);
  const [changed, setChanged] = useState(false);

  const load = useCallback(async () => {
    if (!item) return;
    try {
      const got = await opsApi.quality(item.kind, item.ref_id);
      setQ(got);
      setPilot(got.stage.pilot_group_ids);
      return got;
    } catch (err) {
      message.error(errorText(err));
    }
  }, [item, message]);

  useEffect(() => {
    setQ(null);
    setChanged(false);
    void load().then((got) => got && setDrafts(got.cases.map(toDraft)));
  }, [load]);

  useEffect(() => {
    if (!q?.running) return;
    const timer = window.setInterval(() => void load(), 2000);
    return () => window.clearInterval(timer);
  }, [q?.running, load]);

  if (!item) return null;

  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
      setChanged(true);
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const cases: EvalCase[] = drafts
    .filter((d) => d.question.trim())
    .map((d) => ({ question: d.question.trim(), must_include: splitWords(d.include), must_not: splitWords(d.exclude) }));
  const setDraft = (i: number, patch: Partial<Draft>) =>
    setDrafts((ds) => ds.map((d, j) => (j === i ? { ...d, ...patch } : d)));

  const rule = q?.settings.require_eval
    ? t("mindpool.ops.ruleRequired", { percent: q.settings.pass_percent })
    : t("mindpool.ops.ruleOff");

  return (
    <Drawer width={760} open onClose={() => onClose(changed)} title={t("mindpool.ops.qualityTitle", { name: item.name })}>
      {q ? (
        <Space direction="vertical" style={{ width: "100%" }} size="large">
          <div>
            <Space>
              <Typography.Text strong>{t("mindpool.ops.stage")}</Typography.Text>
              <Tag color={q.stage.stage === "pilot" ? "purple" : "green"}>{t(`mindpool.ops.${q.stage.stage}`)}</Tag>
            </Space>
            <Typography.Paragraph type="secondary" style={{ marginTop: 8 }}>
              {t("mindpool.ops.stageExplain", { rule })}
            </Typography.Paragraph>
            <Space wrap>
              {t("mindpool.ops.pilotGroups")}
              <Select
                mode="multiple"
                style={{ minWidth: 260 }}
                value={pilot}
                onChange={setPilot}
                options={groups.map((g) => ({ value: g.id, label: g.name }))}
              />
              <Button
                onClick={() => void act(() => opsApi.setStage(item.kind, item.ref_id, "pilot", pilot))}
                disabled={!pilot.length}
              >
                {t("mindpool.ops.startPilot")}
              </Button>
              {q.stage.stage === "pilot" ? (
                <Button type="primary" onClick={() => void act(() => opsApi.setStage(item.kind, item.ref_id, "official", []))}>
                  {t("mindpool.ops.promote")}
                </Button>
              ) : null}
            </Space>
          </div>

          <div>
            <Typography.Title level={5}>{t("mindpool.ops.cases")}</Typography.Title>
            <Typography.Paragraph type="secondary">{t("mindpool.ops.casesExplain")}</Typography.Paragraph>
            {drafts.map((d, i) => (
              <Space key={i} direction="vertical" style={{ width: "100%", marginBottom: 12 }}>
                <Input.TextArea
                  rows={2}
                  value={d.question}
                  placeholder={t("mindpool.ops.caseQuestion")}
                  onChange={(e) => setDraft(i, { question: e.target.value })}
                />
                <Space.Compact style={{ width: "100%" }}>
                  <Input
                    addonBefore={t("mindpool.ops.mustInclude")}
                    value={d.include}
                    onChange={(e) => setDraft(i, { include: e.target.value })}
                  />
                  <Input
                    addonBefore={t("mindpool.ops.mustNot")}
                    value={d.exclude}
                    onChange={(e) => setDraft(i, { exclude: e.target.value })}
                  />
                  <Button danger onClick={() => setDrafts((ds) => ds.filter((_, j) => j !== i))}>
                    ×
                  </Button>
                </Space.Compact>
              </Space>
            ))}
            <Space>
              <Button onClick={() => setDrafts((ds) => [...ds, { question: "", include: "", exclude: "" }])}>
                {t("mindpool.ops.addCase")}
              </Button>
              <Button onClick={() => void act(() => opsApi.saveCases(item.kind, item.ref_id, cases))}>
                {t("mindpool.ops.saveCases")}
              </Button>
              <Button
                type="primary"
                loading={q.running}
                disabled={!q.cases.length}
                onClick={() => void act(() => opsApi.runEval(item.kind, item.ref_id))}
              >
                {q.running ? t("mindpool.ops.running") : t("mindpool.ops.runEval")}
              </Button>
            </Space>
          </div>

          <div>
            <Typography.Title level={5}>{t("mindpool.ops.runs")}</Typography.Title>
            {q.runs.length ? (
              <Collapse
                size="small"
                items={q.runs.map((r) => ({
                  key: r.id,
                  label: (
                    <Space>
                      {dayjs.unix(r.started_at).format("MM-DD HH:mm")}
                      {r.status === "running" ? (
                        <Tag color="blue">{t("mindpool.ops.running")}</Tag>
                      ) : r.status === "error" ? (
                        <Tag color="red">{r.error || "error"}</Tag>
                      ) : (
                        <Tag color={passRate(r) >= q.settings.pass_percent ? "green" : "orange"}>
                          {t("mindpool.ops.passed", { passed: r.passed, total: r.total })}
                        </Tag>
                      )}
                      <Typography.Text type="secondary">{r.model}</Typography.Text>
                    </Space>
                  ),
                  children: (
                    <Space direction="vertical" style={{ width: "100%" }}>
                      {r.results.map((res) => (
                        <div key={res.case_id}>
                          <Space wrap>
                            <Tag color={res.passed ? "green" : "red"}>{res.passed ? "✓" : "✗"}</Tag>
                            <b>{res.question}</b>
                            {res.missing.length ? (
                              <Typography.Text type="danger">
                                {t("mindpool.ops.missing", { words: res.missing.join("，") })}
                              </Typography.Text>
                            ) : null}
                            {res.forbidden.length ? (
                              <Typography.Text type="danger">
                                {t("mindpool.ops.forbidden", { words: res.forbidden.join("，") })}
                              </Typography.Text>
                            ) : null}
                          </Space>
                          <Typography.Paragraph type="secondary" ellipsis={{ rows: 3, expandable: true }}>
                            {res.error || res.answer}
                          </Typography.Paragraph>
                        </div>
                      ))}
                    </Space>
                  ),
                }))}
              />
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("mindpool.ops.noRuns")} />
            )}
          </div>
        </Space>
      ) : null}
    </Drawer>
  );
}
