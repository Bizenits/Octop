/** Searches and reads of company knowledge: everyone's (admin) or one's own. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { serverApi, type KnowledgeUse, type Paged } from "../mindpool/api";
import "../i18n";

const PAGE = 20;

export default function AccessLog({ scope }: { scope: "admin" | "me" }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<Paged<KnowledgeUse> | null>(null);
  const [page, setPage] = useState(1);

  const load = useCallback(async () => {
    try {
      setView(await serverApi.knowledgeLog(scope, PAGE, (page - 1) * PAGE));
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  }, [message, page, scope]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <>
      <Typography.Title level={5} style={{ marginTop: 32 }}>
        {t(`mindpool.knowledge.log.title.${scope}`)}
      </Typography.Title>
      <Typography.Paragraph type="secondary">{t("mindpool.knowledge.log.explain")}</Typography.Paragraph>
      <Table<KnowledgeUse>
        rowKey="id"
        size="small"
        dataSource={view?.rows ?? []}
        locale={{ emptyText: t("mindpool.knowledge.log.none") }}
        pagination={{ current: page, pageSize: PAGE, total: view?.total ?? 0, onChange: setPage, showSizeChanger: false }}
        columns={[
          {
            title: t("mindpool.records.time"),
            dataIndex: "ts",
            width: 150,
            render: (v: number) => dayjs.unix(v).format("YYYY-MM-DD HH:mm"),
          },
          ...(scope === "admin"
            ? [{ title: t("mindpool.admin.user"), dataIndex: "user_label", width: 140 }]
            : []),
          {
            title: t("mindpool.knowledge.log.via"),
            dataIndex: "via",
            width: 140,
            render: (v: string) => t(`mindpool.knowledge.log.vias.${v}`, { defaultValue: v }),
          },
          {
            title: t("mindpool.admin.action"),
            dataIndex: "action",
            width: 100,
            render: (v: string) => t(`mindpool.knowledge.log.actions.${v}`, { defaultValue: v }),
          },
          {
            title: t("mindpool.knowledge.log.got"),
            key: "got",
            render: (_: unknown, r: KnowledgeUse) =>
              r.found ? (
                [...r.items, ...r.docs].map((x) => <div key={x}>{x}</div>)
              ) : (
                <>
                  <Tag color={r.action === "read" ? "orange" : undefined}>
                    {t(`mindpool.knowledge.log.empty.${r.action}`)}
                  </Tag>
                  {r.items.join("、")}
                </>
              ),
          },
        ]}
      />
    </>
  );
}
