/** Work mode: the company's skill packages and experts on this computer. */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, List, Space, Tag, Typography } from "antd";
import { workApi, type ClientStatus } from "../mindpool/api";
import "../i18n";

export default function ClientCatalogCard({
  status,
  onChange,
  className,
}: {
  status: ClientStatus;
  onChange: () => Promise<void>;
  className?: string;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [busy, setBusy] = useState<string | null>(null);
  const items = status.catalog ?? [];

  const run = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key);
    try {
      await fn();
      await onChange();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className={className}>
      <Space style={{ width: "100%", justifyContent: "space-between" }}>
        <Typography.Title level={5} style={{ margin: 0 }}>
          {t("mindpool.catalog.clientTitle")}
        </Typography.Title>
        <Button size="small" loading={busy === "sync"} onClick={() => void run("sync", () => workApi.syncCatalog())}>
          {t("mindpool.catalog.syncNow")}
        </Button>
      </Space>
      <Typography.Paragraph type="secondary" style={{ marginTop: 8 }}>
        {t("mindpool.catalog.clientExplain")}
      </Typography.Paragraph>
      {status.catalog_error ? <Typography.Paragraph type="danger">{status.catalog_error}</Typography.Paragraph> : null}
      <List
        size="small"
        dataSource={items}
        locale={{ emptyText: t("mindpool.catalog.clientEmpty") }}
        renderItem={(i) => {
          const key = `${i.kind}:${i.ref_id}`;
          return (
            <List.Item
              actions={[
                i.installed ? (
                  <Tag key="s" color={i.up_to_date ? "green" : "blue"}>
                    {t(i.up_to_date ? "mindpool.catalog.installed" : "mindpool.catalog.updating")}
                  </Tag>
                ) : (
                  <Button
                    key="b"
                    size="small"
                    type="primary"
                    loading={busy === key}
                    onClick={() => void run(key, () => workApi.installCatalogItem(i.kind, i.ref_id))}
                  >
                    {t("mindpool.catalog.install")}
                  </Button>
                ),
              ]}
            >
              <List.Item.Meta
                title={
                  <Space size={6}>
                    {i.name}
                    <Tag>{t(`mindpool.catalog.kind.${i.kind}`)}</Tag>
                    {i.required ? <Tag color="orange">{t("mindpool.catalog.required")}</Tag> : null}
                    {i.stage === "pilot" ? <Tag color="purple">{t("mindpool.ops.pilot")}</Tag> : null}
                  </Space>
                }
                description={[i.description, i.note].filter(Boolean).join(" · ")}
              />
            </List.Item>
          );
        }}
      />
    </div>
  );
}
