/** Work mode: share a skill package made on this computer with the company (batch 14). */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Input, List, Modal, Space, Tag, Typography } from "antd";
import { opsApi, type Submission } from "./api";
import "../i18n";

const STATUS_COLOR = { pending: "blue", approved: "green", rejected: "default" } as const;

export default function ShareSkillsCard({ className }: { className?: string }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [data, setData] = useState<{
    can_share: boolean;
    packages: { id: string; name: string; description: string }[];
    shared: Submission[];
  } | null>(null);
  const [sharing, setSharing] = useState<{ id: string; name: string } | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await opsApi.localSkills());
    } catch {
      setData(null);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  if (!data) return null;

  const share = async () => {
    if (!sharing) return;
    setBusy(true);
    try {
      await opsApi.share(sharing.id, note);
      message.success(t("mindpool.ops.shared"));
      setSharing(null);
      setNote("");
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={className}>
      <Typography.Title level={5} style={{ margin: 0 }}>
        {t("mindpool.ops.shareTitle")}
      </Typography.Title>
      <Typography.Paragraph type="secondary" style={{ marginTop: 8 }}>
        {data.can_share ? t("mindpool.ops.shareExplain") : t("mindpool.ops.shareOnlyWork")}
      </Typography.Paragraph>
      <List
        size="small"
        dataSource={data.packages}
        locale={{ emptyText: t("mindpool.ops.noLocal") }}
        renderItem={(p) => (
          <List.Item
            actions={[
              <Button key="s" size="small" disabled={!data.can_share} onClick={() => setSharing(p)}>
                {t("mindpool.ops.share")}
              </Button>,
            ]}
          >
            <List.Item.Meta title={p.name} description={p.description} />
          </List.Item>
        )}
      />
      {data.shared.length ? (
        <>
          <Typography.Text strong>{t("mindpool.ops.myShares")}</Typography.Text>
          <List
            size="small"
            dataSource={data.shared}
            renderItem={(s) => (
              <List.Item>
                <Space wrap>
                  {s.name}
                  <Tag color={STATUS_COLOR[s.status]}>{t(`mindpool.ops.${s.status}`)}</Tag>
                  {s.review_note ? <Typography.Text type="secondary">{s.review_note}</Typography.Text> : null}
                </Space>
              </List.Item>
            )}
          />
        </>
      ) : null}
      <Modal
        open={!!sharing}
        title={sharing?.name}
        okText={t("mindpool.ops.share")}
        confirmLoading={busy}
        onOk={() => void share()}
        onCancel={() => setSharing(null)}
      >
        <Typography.Paragraph type="secondary">{t("mindpool.ops.shareExplain")}</Typography.Paragraph>
        <Input.TextArea rows={3} value={note} placeholder={t("mindpool.ops.shareNote")} onChange={(e) => setNote(e.target.value)} />
      </Modal>
    </div>
  );
}
