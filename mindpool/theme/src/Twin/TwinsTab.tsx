/** Company server admin: digital twins, sharing requests and handing over a leaver's twin. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Button, Drawer, Modal, Popconfirm, Select, Space, Switch, Table, Tag, Typography } from "antd";
import { serverApi, type TwinItem, type TwinRow, type TwinsView } from "../mindpool/api";
import "../i18n";

const text = (err: unknown) => (err instanceof Error ? err.message : String(err));

export default function TwinsTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<TwinsView | null>(null);
  const [look, setLook] = useState<{ row: TwinRow; items: Omit<TwinItem, "id" | "enabled">[] } | null>(null);
  const [groups, setGroups] = useState<string[]>([]);
  const [handing, setHanding] = useState<TwinRow | null>(null);
  const [successor, setSuccessor] = useState<number | undefined>();

  const run = useCallback(
    async (fn: () => Promise<TwinsView>) => {
      try {
        setView(await fn());
        return true;
      } catch (err) {
        message.error(text(err));
        return false;
      }
    },
    [message],
  );
  useEffect(() => {
    void run(serverApi.twins);
  }, [run]);

  const openLook = async (row: TwinRow) => {
    try {
      setLook({ row, items: (await serverApi.twinContent(row.user_id)).items });
      setGroups(row.shared_groups);
    } catch (err) {
      message.error(text(err));
    }
  };
  const decide = async (approve: boolean) => {
    if (look && (await run(() => serverApi.decideTwinShare(look.row.user_id, approve, groups)))) setLook(null);
  };
  const handOver = async () => {
    if (handing && (await run(() => serverApi.handOverTwin(handing.user_id, true, successor ?? 0)))) setHanding(null);
  };

  return (
    <>
      <Typography.Paragraph type="secondary">{t("mindpool.twin.adminExplain")}</Typography.Paragraph>
      <Space style={{ marginBottom: 12 }}>
        <Switch
          checked={!!view?.settings.enabled}
          aria-label={t("mindpool.twin.enabled")}
          onChange={(on) =>
            void run(() => serverApi.saveTwinSettings({ enabled: on, min_score: view?.settings.min_score ?? 0 }))
          }
        />
        {t("mindpool.twin.enabled")}
        <span style={{ marginLeft: 16 }}>{t("mindpool.twinPick.minScore")}</span>
        <Select
          style={{ width: 160 }}
          value={view?.settings.min_score ?? 0}
          onChange={(min_score: number) =>
            void run(() => serverApi.saveTwinSettings({ enabled: !!view?.settings.enabled, min_score }))
          }
          options={[0, 3, 4, 5].map((n) => ({ value: n, label: n ? t("mindpool.twinPick.atLeast", { n }) : t("mindpool.twinPick.any") }))}
        />
      </Space>
      {view?.settings.enabled && !view.model_ready ? (
        <Alert type="warning" message={t("mindpool.twin.needModel")} style={{ marginBottom: 12 }} />
      ) : null}
      <Table<TwinRow>
        rowKey="user_id"
        size="small"
        dataSource={view?.twins ?? []}
        pagination={{ pageSize: 20 }}
        locale={{ emptyText: t("mindpool.twin.none") }}
        columns={[
          {
            title: t("mindpool.twin.owner"),
            key: "owner",
            render: (_: unknown, r: TwinRow) => (
              <>
                {r.user_label} {r.user_active ? null : <Tag color="red">{t("mindpool.twin.left")}</Tag>}
              </>
            ),
          },
          { title: t("mindpool.twin.items"), dataIndex: "items", width: 80 },
          {
            title: t("mindpool.twin.state"),
            key: "state",
            render: (_: unknown, r: TwinRow) => (
              <Space size={4}>
                <Tag color={r.status === "frozen" ? "blue" : "green"}>
                  {t(r.status === "frozen" ? "mindpool.twin.frozenTag" : "mindpool.twin.active")}
                </Tag>
                {r.successor_id ? t("mindpool.twin.handedTo", { name: r.successor_label }) : null}
              </Space>
            ),
          },
          {
            title: t("mindpool.twin.sharing"),
            dataIndex: "share",
            render: (s: string) => (
              <Tag color={s === "requested" ? "orange" : undefined}>
                {t(`mindpool.twin.shareState.${s}`, { count: 0 }).replace(/\s*[（(].*[）)]/, "")}
              </Tag>
            ),
          },
          { title: t("mindpool.twin.tokens"), dataIndex: "tokens", render: (n: number) => n.toLocaleString() },
          {
            title: "",
            key: "act",
            render: (_: unknown, r: TwinRow) => (
              <Space size={4}>
                {r.requested || r.status === "frozen" || r.share === "shared" ? (
                  <Button size="small" type={r.requested ? "primary" : "default"} onClick={() => void openLook(r)}>
                    {t("mindpool.twin.look")}
                  </Button>
                ) : null}
                <Button
                  size="small"
                  onClick={() => {
                    setHanding(r);
                    setSuccessor(r.successor_id || undefined);
                  }}
                >
                  {t("mindpool.twin.handover")}
                </Button>
                {r.status === "frozen" ? (
                  <Popconfirm title={t("mindpool.twin.unfreeze")} onConfirm={() => void run(() => serverApi.handOverTwin(r.user_id, false, 0))}>
                    <Button size="small" type="link">
                      {t("mindpool.twin.unfreeze")}
                    </Button>
                  </Popconfirm>
                ) : null}
              </Space>
            ),
          },
        ]}
      />
      <Drawer
        open={!!look}
        width={640}
        title={look?.row.name}
        onClose={() => setLook(null)}
        footer={
          look?.row.requested ? (
            <Space wrap>
              <Select
                mode="multiple"
                style={{ minWidth: 260 }}
                placeholder={`${t("mindpool.twin.audience")}：${t("mindpool.dept.everyone")}`}
                value={groups}
                onChange={setGroups}
                options={(view?.groups ?? []).map((g) => ({ value: g.id, label: g.name }))}
              />
              <Button type="primary" onClick={() => void decide(true)}>
                {t("mindpool.twin.approve")}
              </Button>
              <Button onClick={() => void decide(false)}>{t("mindpool.twin.decline")}</Button>
            </Space>
          ) : null
        }
      >
        {look?.items.map((i) => (
          <div key={`${i.kind}:${i.title}`} style={{ marginBottom: 16 }}>
            <Tag>{t(`mindpool.twin.kind.${i.kind}`)}</Tag>
            <Typography.Text strong>{i.title}</Typography.Text>
            <Typography.Paragraph style={{ whiteSpace: "pre-wrap", margin: "4px 0 0" }}>{i.content}</Typography.Paragraph>
          </div>
        ))}
      </Drawer>
      <Modal
        open={!!handing}
        title={`${t("mindpool.twin.handover")} · ${handing?.user_label ?? ""}`}
        onCancel={() => setHanding(null)}
        onOk={() => void handOver()}
      >
        <Typography.Paragraph type="secondary">{t("mindpool.twin.handoverHint")}</Typography.Paragraph>
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          style={{ width: "100%" }}
          placeholder={t("mindpool.twin.successor")}
          value={successor}
          onChange={setSuccessor}
          options={(view?.users ?? [])
            .filter((u) => u.id !== handing?.user_id)
            .map((u) => ({ value: u.id, label: u.label }))}
        />
      </Modal>
    </>
  );
}
