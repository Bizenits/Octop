/** Which of my work-mode turns my twin reads next: best scored first, each one can be left out. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import dayjs from "dayjs";
import { App, Button, Checkbox, Drawer, Table, Tag, Typography } from "antd";
import { serverApi, type TwinCandidates } from "../mindpool/api";
import "../i18n";

type Row = TwinCandidates["candidates"][number];

export default function TwinSources({ disabled, onChanged }: { disabled: boolean; onChanged: () => void }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<TwinCandidates | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await serverApi.twinCandidates());
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  }, [message]);

  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  const choose = async (r: Row, use: boolean) => {
    try {
      await serverApi.chooseTwinCandidate(r.record_id, use);
      await load();
      onChanged();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <>
      <Button disabled={disabled} onClick={() => setOpen(true)}>
        {t("mindpool.twinPick.open")}
      </Button>
      <Drawer open={open} width={720} title={t("mindpool.twinPick.title")} onClose={() => setOpen(false)}>
        <Typography.Paragraph type="secondary">
          {data?.min_score
            ? t("mindpool.twinPick.hintFloor", { n: data.min_score, limit: data.limit })
            : t("mindpool.twinPick.hint", { limit: data?.limit ?? 100 })}
        </Typography.Paragraph>
        <Table<Row>
          rowKey="record_id"
          size="small"
          dataSource={data?.candidates ?? []}
          pagination={{ pageSize: 20 }}
          locale={{ emptyText: t("mindpool.twin.noRecords") }}
          columns={[
            {
              title: t("mindpool.twinPick.use"),
              key: "use",
              width: 70,
              render: (_: unknown, r) => (
                <Checkbox
                  checked={!r.skipped && r.eligible}
                  disabled={!r.eligible}
                  aria-label={t("mindpool.twinPick.use")}
                  onChange={(e) => void choose(r, e.target.checked)}
                />
              ),
            },
            {
              title: t("mindpool.twinPick.score"),
              dataIndex: "score",
              width: 90,
              render: (n: number, r) =>
                n ? (
                  <Tag color={n >= 4 ? "green" : n <= 2 ? "red" : undefined}>
                    {n} / 5{r.task_type ? ` · ${r.task_type}` : ""}
                  </Tag>
                ) : (
                  <Tag>{t("mindpool.twinPick.unscored")}</Tag>
                ),
            },
            { title: t("mindpool.twinPick.question"), dataIndex: "question", ellipsis: true },
            { title: t("mindpool.twinPick.project"), dataIndex: "project", width: 120, ellipsis: true },
            { title: t("mindpool.twinPick.when"), dataIndex: "ts", width: 110, render: (v: number) => dayjs.unix(v).format("MM-DD HH:mm") },
          ]}
        />
      </Drawer>
    </>
  );
}
