/** Company server admin: which skill packages and experts go to work instances. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Input, Popconfirm, Select, Space, Switch, Table, Tag, Typography } from "antd";
import { serverApi, type CatalogKind, type CatalogItem, type CatalogView } from "../mindpool/api";
import QualityDrawer from "../Ops/QualityDrawer";
import { passRate } from "../Ops/api";
import "../i18n";

interface Row {
  kind: CatalogKind;
  ref_id: string;
  name: string;
  description: string;
  published: boolean;
  required: boolean;
  note: string;
  group_ids: string[];
  stage: "pilot" | "official";
  last_eval: CatalogItem["last_eval"];
}

export default function CatalogTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<CatalogView | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [quality, setQuality] = useState<Row | null>(null);

  const load = useCallback(async () => {
    try {
      setView(await serverApi.catalog());
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const rows = (kind: CatalogKind): Row[] =>
    (view?.available[kind] ?? []).map((a) => {
      const item = view?.items.find((i) => i.kind === kind && i.ref_id === a.ref_id);
      return { kind, ...a, published: !!item, required: !!item?.required, note: item?.note ?? "", group_ids: item?.group_ids ?? [], stage: item?.stage ?? "official", last_eval: item?.last_eval ?? null };
    });

  const put = async (r: Row, required: boolean, groups = r.group_ids) => {
    try {
      await serverApi.putCatalog(r.kind, r.ref_id, required, notes[r.ref_id] ?? r.note, groups);
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const remove = async (r: Row) => {
    try {
      await serverApi.deleteCatalog(r.kind, r.ref_id);
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const table = (kind: CatalogKind) => (
    <Table<Row>
      rowKey="ref_id"
      size="small"
      pagination={false}
      dataSource={rows(kind)}
      locale={{ emptyText: t(`mindpool.catalog.empty.${kind}`) }}
      columns={[
        { title: t("mindpool.catalog.name"), dataIndex: "name", width: 200 },
        { title: t("mindpool.catalog.description"), dataIndex: "description", ellipsis: true },
        {
          title: t("mindpool.catalog.state"),
          key: "state",
          width: 120,
          render: (_: unknown, r: Row) =>
            r.published ? (
              <Space size={2} wrap>
                <Tag color={r.required ? "orange" : "green"}>
                  {t(r.required ? "mindpool.catalog.required" : "mindpool.catalog.optional")}
                </Tag>
                {r.stage === "pilot" ? <Tag color="purple">{t("mindpool.ops.pilot")}</Tag> : null}
                {r.last_eval && r.last_eval.status === "ok" ? (
                  <Tag title={t("mindpool.ops.lastEval")}>{passRate(r.last_eval)}%</Tag>
                ) : null}
              </Space>
            ) : (
              <Tag>{t("mindpool.catalog.notPublished")}</Tag>
            ),
        },
        {
          title: t("mindpool.catalog.note"),
          key: "note",
          width: 160,
          render: (_: unknown, r: Row) => (
            <Input
              size="small"
              defaultValue={r.note}
              placeholder={t("mindpool.catalog.notePlaceholder")}
              onChange={(e) => setNotes((n) => ({ ...n, [r.ref_id]: e.target.value }))}
            />
          ),
        },
        {
          title: t("mindpool.dept.audience"),
          key: "groups",
          width: 200,
          render: (_: unknown, r: Row) => (
            <Select
              mode="multiple"
              size="small"
              style={{ width: "100%" }}
              disabled={!r.published}
              value={r.group_ids}
              placeholder={t("mindpool.dept.everyone")}
              onChange={(v: string[]) => void put(r, r.required, v)}
              options={(view?.groups ?? []).map((g) => ({ value: g.id, label: g.name }))}
            />
          ),
        },
        {
          title: "",
          key: "act",
          width: 360,
          render: (_: unknown, r: Row) => (
            <Space size={4}>
              {r.published ? (
                <>
                  <Switch
                    size="small"
                    checked={r.required}
                    checkedChildren={t("mindpool.catalog.required")}
                    unCheckedChildren={t("mindpool.catalog.optional")}
                    onChange={(v) => void put(r, v)}
                  />
                  <Button size="small" onClick={() => void put(r, r.required)}>
                    {t("mindpool.catalog.saveNote")}
                  </Button>
                  <Button size="small" onClick={() => setQuality(r)}>
                    {t("mindpool.ops.quality")}
                  </Button>
                  <Popconfirm title={t("mindpool.catalog.unpublishConfirm")} onConfirm={() => void remove(r)}>
                    <Button size="small" type="link" danger>
                      {t("mindpool.catalog.unpublish")}
                    </Button>
                  </Popconfirm>
                </>
              ) : (
                <>
                  <Button size="small" type="primary" onClick={() => void put(r, true)}>
                    {t("mindpool.catalog.publishRequired")}
                  </Button>
                  <Button size="small" onClick={() => void put(r, false)}>
                    {t("mindpool.catalog.publishOptional")}
                  </Button>
                </>
              )}
            </Space>
          ),
        },
      ]}
    />
  );

  return (
    <>
      <Typography.Paragraph type="secondary">{t("mindpool.catalog.explain")}</Typography.Paragraph>
      <Typography.Title level={5}>{t("mindpool.catalog.packages")}</Typography.Title>
      {table("skill_package")}
      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.catalog.experts")}
      </Typography.Title>
      {table("expert")}
      {quality ? (
        <QualityDrawer
          item={quality}
          groups={view?.groups ?? []}
          onClose={(changed) => {
            setQuality(null);
            if (changed) void load();
          }}
        />
      ) : null}
    </>
  );
}
