/** Auditor: the monthly random sample of work records and its report. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, DatePicker, Drawer, Input, InputNumber, Space, Switch, Table, Tag, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import RecordDetail from "../WorkRecords/RecordDetail";
import { serverApi, type WorkRecord } from "../mindpool/api";
import {
  complianceApi,
  errorText,
  type SpotCheck,
  type SpotCheckDetail,
  type SpotCheckItem,
  type SpotCheckSettings,
} from "./api";
import "../i18n";

export default function SpotChecksTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [settings, setSettings] = useState<SpotCheckSettings | null>(null);
  const [checks, setChecks] = useState<SpotCheck[]>([]);
  const [open, setOpen] = useState<SpotCheckDetail | null>(null);
  const [item, setItem] = useState<SpotCheckItem | null>(null);
  const [record, setRecord] = useState<WorkRecord | null>(null);
  const [note, setNote] = useState("");
  const [month, setMonth] = useState<Dayjs | null>(dayjs());

  const run = useCallback(
    async (work: () => Promise<void>) => {
      try {
        await work();
      } catch (err) {
        message.error(errorText(err));
      }
    },
    [message],
  );
  const load = useCallback(
    () =>
      run(async () => {
        const v = await complianceApi.spotChecks();
        setSettings(v.settings);
        setChecks(v.checks);
      }),
    [run],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const look = (i: SpotCheckItem) =>
    run(async () => {
      setItem(i);
      setNote(i.note);
      setRecord(null);
      if (!i.gone) setRecord(await serverApi.record(i.record_id));
    });
  const mark = (result: "ok" | "issue") =>
    run(async () => {
      if (!open || !item) return;
      setOpen(await complianceApi.markSpotCheck(open.id, item.id, result, note));
      setItem(null);
      await load();
    });
  const draw = () =>
    run(async () => {
      if (!month) return;
      setOpen(await complianceApi.drawSpotCheck(month.format("YYYY-MM")));
      await load();
    });
  const download = (c: SpotCheck) =>
    run(async () => {
      const url = URL.createObjectURL(await complianceApi.spotReport(c.id));
      const a = document.createElement("a");
      a.href = url;
      a.download = `spot-check-${c.month}.md`;
      a.click();
      URL.revokeObjectURL(url);
    });
  const saveSettings = (next: SpotCheckSettings) =>
    run(async () => {
      setSettings(await complianceApi.saveSpotChecks(next));
      message.success(t("mindpool.dept.companySaved"));
    });

  return (
    <>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 860 }}>
        {t("mindpool.compliance.spot.explain")}
      </Typography.Paragraph>
      {settings ? (
        <Space wrap style={{ marginBottom: 12 }}>
          <Switch checked={settings.enabled} onChange={(enabled) => void saveSettings({ ...settings, enabled })} />
          <span>{t("mindpool.compliance.spot.auto")}</span>
          <span>{t("mindpool.compliance.spot.sample")}</span>
          <InputNumber
            min={1}
            max={500}
            value={settings.sample}
            onChange={(v) => setSettings({ ...settings, sample: v ?? 20 })}
          />
          <span>{t("mindpool.compliance.spot.perPerson")}</span>
          <InputNumber
            min={1}
            max={50}
            value={settings.per_person}
            onChange={(v) => setSettings({ ...settings, per_person: v ?? 3 })}
          />
          <Button onClick={() => void saveSettings(settings)}>{t("mindpool.dept.save")}</Button>
        </Space>
      ) : null}
      <div>
        <Space style={{ marginBottom: 12 }}>
          <DatePicker picker="month" value={month} onChange={setMonth} disabledDate={(d) => d.isAfter(dayjs(), "month")} />
          <Button type="primary" disabled={!month} onClick={() => void draw()}>
            {t("mindpool.compliance.spot.draw")}
          </Button>
        </Space>
      </div>
      <Table<SpotCheck>
        rowKey="id"
        size="small"
        dataSource={checks}
        locale={{ emptyText: t("mindpool.compliance.spot.none") }}
        pagination={{ pageSize: 12 }}
        columns={[
          {
            title: t("mindpool.compliance.spot.month"),
            key: "month",
            render: (_: unknown, c) => (
              <>
                {c.month} {c.totals.partial ? <Tag color="gold">{t("mindpool.compliance.spot.partial")}</Tag> : null}
              </>
            ),
          },
          {
            title: t("mindpool.compliance.spot.total"),
            key: "total",
            render: (_: unknown, c) => t("mindpool.compliance.spot.totalOf", { records: c.totals.records, people: c.totals.people }),
          },
          {
            title: t("mindpool.compliance.spot.progress"),
            key: "progress",
            render: (_: unknown, c) => `${c.reviewed} / ${c.sampled}`,
          },
          { title: t("mindpool.compliance.spot.issues"), dataIndex: "issues" },
          {
            title: t("mindpool.compliance.spot.drawn"),
            key: "drawn",
            render: (_: unknown, c) =>
              `${dayjs.unix(c.created_at).format("YYYY-MM-DD HH:mm")}${c.automatic ? `（${t("mindpool.compliance.spot.byServer")}）` : ""}`,
          },
          {
            title: "",
            key: "act",
            render: (_: unknown, c) => (
              <Space>
                <Button size="small" onClick={() => void run(async () => setOpen(await complianceApi.spotCheck(c.id)))}>
                  {t("mindpool.compliance.spot.look")}
                </Button>
                <Button size="small" onClick={() => void download(c)}>
                  {t("mindpool.compliance.spot.download")}
                </Button>
              </Space>
            ),
          },
        ]}
      />
      <Drawer
        open={!!open}
        width={860}
        title={t("mindpool.compliance.spot.title", { month: open?.month })}
        onClose={() => setOpen(null)}
      >
        <Table<SpotCheckItem>
          rowKey="id"
          size="small"
          dataSource={open?.items ?? []}
          pagination={{ pageSize: 20 }}
          onRow={(i) => ({ onClick: () => void look(i), style: { cursor: "pointer" } })}
          columns={[
            {
              title: t("mindpool.records.time"),
              dataIndex: "ts",
              width: 120,
              render: (v: number) => dayjs.unix(v).format("MM-DD HH:mm"),
            },
            { title: t("mindpool.admin.user"), dataIndex: "user_label", width: 120 },
            { title: t("mindpool.records.project"), dataIndex: "project", render: (v: string) => v || "—" },
            {
              title: t("mindpool.compliance.spot.result"),
              key: "result",
              render: (_: unknown, i) => (
                <>
                  <Tag color={{ ok: "green", issue: "red", "": undefined }[i.result]}>
                    {t(`mindpool.compliance.spot.results.${i.result || "todo"}`)}
                  </Tag>
                  {i.note}
                </>
              ),
            },
          ]}
        />
        <Drawer
          open={!!item}
          width={720}
          title={item?.user_label}
          onClose={() => setItem(null)}
          footer={
            <Space direction="vertical" style={{ width: "100%" }}>
              <Input.TextArea
                rows={2}
                maxLength={1000}
                value={note}
                placeholder={t("mindpool.compliance.spot.note")}
                onChange={(e) => setNote(e.target.value)}
              />
              <Space>
                <Button type="primary" onClick={() => void mark("ok")}>
                  {t("mindpool.compliance.spot.results.ok")}
                </Button>
                <Button danger disabled={!note.trim()} onClick={() => void mark("issue")}>
                  {t("mindpool.compliance.spot.results.issue")}
                </Button>
              </Space>
            </Space>
          }
        >
          {item?.gone ? t("mindpool.compliance.spot.gone") : record ? <RecordDetail rec={record} /> : null}
        </Drawer>
      </Drawer>
    </>
  );
}
