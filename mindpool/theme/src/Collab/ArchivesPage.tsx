/** Company server: my archived results and my departments' team space (batch 15). */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Empty, List, Popconfirm, Select, Space, Switch, Tabs, Tag, Typography } from "antd";
import dayjs from "dayjs";
import PageShell from "@/layouts/PageShell";
import { saveBlobAsFile } from "@/utils/saveBlobAsFile";
import { collabApi, linkUrl, type Archive } from "./api";
import "../i18n";

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));
const kb = (n: number) => (n < 1024 * 1024 ? `${Math.ceil(n / 1024)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);

export function ArchiveFiles({
  archive,
  fetchFile,
}: {
  archive: Archive;
  fetchFile: (n: number) => Promise<Blob>;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const download = async (n: number) => {
    try {
      await saveBlobAsFile(await fetchFile(n), archive.files[n].path.split("/").pop() || "file");
    } catch (err) {
      message.error(t("mindpool.home.downloadFailed", { reason: errorText(err) }));
    }
  };
  return (
    <Space direction="vertical" size={2} style={{ width: "100%" }}>
      {archive.files.map((f, n) => (
        <Space key={f.path} size={6}>
          <Button size="small" type="link" style={{ padding: 0 }} onClick={() => void download(n)}>
            {f.path}
          </Button>
          <Typography.Text type="secondary">{kb(f.size)}</Typography.Text>
        </Space>
      ))}
    </Space>
  );
}

function Mine() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [items, setItems] = useState<Archive[] | null>(null);
  const [days, setDays] = useState(7);
  const load = useCallback(async () => {
    try {
      setItems((await collabApi.mine()).items);
    } catch (err) {
      message.error(errorText(err));
    }
  }, [message]);
  useEffect(() => {
    void load();
  }, [load]);
  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };
  const share = async (a: Archive) => {
    try {
      const got = await collabApi.link(a.id, days);
      const url = linkUrl(got.path);
      await navigator.clipboard?.writeText(url).catch(() => undefined);
      message.success(t("mindpool.collab.linkCopied", { days: got.days }));
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };
  if (!items) return null;
  if (!items.length) return <Empty description={t("mindpool.collab.noMine")} />;
  return (
    <>
      <Space style={{ marginBottom: 12 }}>
        {t("mindpool.collab.linkDays")}
        <Select
          size="small"
          value={days}
          onChange={setDays}
          options={[1, 7, 30, 90].map((d) => ({ value: d, label: t("mindpool.collab.days", { n: d }) }))}
        />
      </Space>
      <List
        dataSource={items}
        renderItem={(a) => {
          const active = (a.links ?? []).filter((l) => l.active);
          return (
            <List.Item
              actions={[
                <Space key="team" size={4}>
                  <Switch size="small" checked={a.team} onChange={(v) => void act(() => collabApi.setTeam(a.id, v))} />
                  {t("mindpool.collab.inTeam")}
                </Space>,
                <Button key="share" size="small" onClick={() => void share(a)}>
                  {t("mindpool.collab.makeLink")}
                </Button>,
                active.length ? (
                  <Button key="revoke" size="small" onClick={() => void act(() => collabApi.revoke(a.id))}>
                    {t("mindpool.collab.revoke", { n: active.length })}
                  </Button>
                ) : null,
                <Popconfirm key="del" title={t("mindpool.collab.deleteConfirm")} onConfirm={() => void act(() => collabApi.remove(a.id))}>
                  <Button size="small" danger type="link">
                    {t("mindpool.collab.delete")}
                  </Button>
                </Popconfirm>,
              ].filter(Boolean)}
            >
              <List.Item.Meta
                title={
                  <Space wrap>
                    {a.title}
                    {a.project_name ? <Tag>{a.project_name}</Tag> : null}
                    {a.team ? <Tag color="blue">{a.groups.join("、")}</Tag> : null}
                    {active.length ? (
                      <Tag color="green">
                        {t("mindpool.collab.linkViews", { n: active.reduce((s, l) => s + l.views, 0) })}
                      </Tag>
                    ) : null}
                  </Space>
                }
                description={
                  <>
                    <Typography.Text type="secondary">
                      {dayjs.unix(a.ts).format("YYYY-MM-DD HH:mm")} · {kb(a.size)}
                      {a.note ? ` · ${a.note}` : ""}
                    </Typography.Text>
                    <ArchiveFiles archive={a} fetchFile={(n) => collabApi.file(a.id, n)} />
                  </>
                }
              />
            </List.Item>
          );
        }}
      />
    </>
  );
}

function Team() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [items, setItems] = useState<Archive[] | null>(null);
  useEffect(() => {
    collabApi
      .space()
      .then((r) => setItems(r.items))
      .catch((err) => message.error(errorText(err)));
  }, [message]);
  if (!items) return null;
  if (!items.length) return <Empty description={t("mindpool.collab.noTeam")} />;
  return (
    <List
      dataSource={items}
      renderItem={(a) => (
        <List.Item>
          <List.Item.Meta
            title={
              <Space wrap>
                {a.title}
                <Tag>{a.source === "job" ? t("mindpool.collab.fromJob") : a.user_label}</Tag>
                {a.groups.map((g) => (
                  <Tag key={g} color="blue">
                    {g}
                  </Tag>
                ))}
              </Space>
            }
            description={
              <>
                <Typography.Text type="secondary">
                  {dayjs.unix(a.ts).format("YYYY-MM-DD HH:mm")}
                  {a.note ? ` · ${a.note}` : ""}
                </Typography.Text>
                <ArchiveFiles archive={a} fetchFile={(n) => collabApi.file(a.id, n)} />
              </>
            }
          />
        </List.Item>
      )}
    />
  );
}

export default function ArchivesPage() {
  const { t } = useTranslation();
  return (
    <PageShell title={t("mindpool.collab.title")} subtitle={t("mindpool.collab.subtitle")}>
      <Tabs
        items={[
          { key: "mine", label: t("mindpool.collab.mine"), children: <Mine /> },
          { key: "team", label: t("mindpool.collab.team"), children: <Team /> },
        ]}
      />
    </PageShell>
  );
}
