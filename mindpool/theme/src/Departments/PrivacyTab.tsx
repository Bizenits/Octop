/** Company server admin: delete what the server holds about one employee. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Checkbox, Input, Select, Space, Table, Typography } from "antd";
import dayjs from "dayjs";
import { serverApi, type PrivacyView } from "../mindpool/api";
import "../i18n";

const text = (err: unknown) => (err instanceof Error ? err.message : String(err));

export default function PrivacyTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<PrivacyView | null>(null);
  const [userId, setUserId] = useState<number | undefined>();
  const [counts, setCounts] = useState<Record<string, number> | null>(null);
  const [typed, setTyped] = useState("");
  const [dropAdopted, setDropAdopted] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setView(await serverApi.privacy());
    } catch (err) {
      message.error(text(err));
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const pick = async (id: number) => {
    setUserId(id);
    setTyped("");
    setCounts(null);
    try {
      setCounts(await serverApi.privacyCounts(id));
    } catch (err) {
      message.error(text(err));
    }
  };

  const user = view?.users.find((u) => u.id === userId);
  const erase = async () => {
    if (!user) return;
    setBusy(true);
    try {
      await serverApi.erase(user.id, typed, dropAdopted);
      message.success(t("mindpool.privacy.erased"));
      await Promise.all([load(), pick(user.id)]);
    } catch (err) {
      message.error(text(err));
    } finally {
      setBusy(false);
    }
  };

  const name = (k: string) => t(`mindpool.privacy.items.${k}`, { defaultValue: k });
  return (
    <>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 860 }}>
        {t("mindpool.privacy.explain")}
      </Typography.Paragraph>
      <Select
        showSearch
        optionFilterProp="label"
        style={{ width: 280 }}
        placeholder={t("mindpool.privacy.pick")}
        value={userId}
        onChange={(id: number) => void pick(id)}
        options={(view?.users ?? []).map((u) => ({
          value: u.id,
          label: u.active ? u.label : `${u.label}（${t("mindpool.privacy.disabled")}）`,
        }))}
      />
      {user && counts ? (
        <div style={{ maxWidth: 560, marginTop: 16 }}>
          <Table
            size="small"
            rowKey="key"
            pagination={false}
            dataSource={Object.entries(counts).map(([key, n]) => ({ key, n }))}
            columns={[
              { title: t("mindpool.privacy.item"), dataIndex: "key", render: name },
              { title: t("mindpool.privacy.count"), dataIndex: "n", width: 100 },
            ]}
          />
          <Space direction="vertical" style={{ width: "100%", marginTop: 16 }}>
            <Checkbox checked={dropAdopted} onChange={(e) => setDropAdopted(e.target.checked)}>
              {t("mindpool.privacy.dropAdopted")}
            </Checkbox>
            <Space>
              <Input
                style={{ width: 280 }}
                placeholder={t("mindpool.privacy.confirm", { name: user.username })}
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
              />
              <Button danger type="primary" loading={busy} disabled={typed.trim() !== user.username} onClick={() => void erase()}>
                {t("mindpool.privacy.erase")}
              </Button>
            </Space>
          </Space>
        </div>
      ) : null}
      {view?.erasures.length ? (
        <>
          <Typography.Title level={5} style={{ marginTop: 24 }}>
            {t("mindpool.privacy.history")}
          </Typography.Title>
          <Table
            size="small"
            rowKey="id"
            pagination={{ pageSize: 20 }}
            dataSource={view.erasures}
            columns={[
              { title: t("mindpool.records.time"), dataIndex: "ts", render: (v: number) => dayjs.unix(v).format("YYYY-MM-DD HH:mm") },
              { title: t("mindpool.admin.user"), dataIndex: "user_label" },
              { title: t("mindpool.privacy.by"), dataIndex: "done_by_label" },
              {
                title: t("mindpool.privacy.item"),
                dataIndex: "counts",
                render: (c: Record<string, number>) =>
                  Object.entries(c)
                    .filter(([, n]) => n > 0)
                    .map(([k, n]) => `${name(k)} ${n}`)
                    .join("；"),
              },
            ]}
          />
        </>
      ) : null}
    </>
  );
}
