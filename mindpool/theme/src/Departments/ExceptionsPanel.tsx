/** Person exceptions (batch 17): one person's own settings over their departments, and a
 * look at what applies to anyone and where each setting comes from. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  App,
  Button,
  Descriptions,
  Drawer,
  Form,
  Input,
  Popconfirm,
  Radio,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import {
  serverApi,
  type DepartmentsView,
  type EffectiveView,
  type PersonException,
  type PersonExceptionRow,
  type SettingSource,
} from "../mindpool/api";
import { OverrideFields, changes } from "./DepartmentsTab";
import "../i18n";

const text = (err: unknown) => (err instanceof Error ? err.message : String(err));
const EMPTY: PersonException = { note: "", until: "", work: {}, personal: {} };

/** "公司" / "部门：销售部" / "个人例外" for a setting. */
export function SourceTag({ source }: { source?: SettingSource }) {
  const { t } = useTranslation();
  if (!source || source.kind === "company") return <Tag>{t("mindpool.exception.fromCompany")}</Tag>;
  if (source.kind === "department")
    return <Tag color="blue">{t("mindpool.exception.fromDepartment", { name: source.name })}</Tag>;
  return <Tag color="orange">{t("mindpool.exception.fromPerson")}</Tag>;
}

function EffectiveLookup({ view }: { view: DepartmentsView }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [who, setWho] = useState<number | undefined>();
  const [mode, setMode] = useState<"work" | "personal">("work");
  const [eff, setEff] = useState<EffectiveView | null>(null);

  useEffect(() => {
    if (who === undefined) return;
    serverApi.effective(who, mode).then(setEff, (err) => message.error(text(err)));
  }, [who, mode, message]);

  const v = eff?.values;
  const quota = (n: number) => (n ? n.toLocaleString() : t("mindpool.work.noLimit"));
  return (
    <>
      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.exception.lookTitle")}
      </Typography.Title>
      <Typography.Paragraph type="secondary">{t("mindpool.exception.lookHint")}</Typography.Paragraph>
      <Space style={{ marginBottom: 12 }}>
        <Select
          showSearch
          optionFilterProp="label"
          style={{ width: 240 }}
          placeholder={t("mindpool.exception.person")}
          value={who}
          onChange={setWho}
          options={view.users.map((u) => ({ value: u.id, label: u.label }))}
        />
        <Radio.Group value={mode} onChange={(e) => setMode(e.target.value)}>
          <Radio.Button value="work">{t("mindpool.dept.work")}</Radio.Button>
          <Radio.Button value="personal">{t("mindpool.dept.personal")}</Radio.Button>
        </Radio.Group>
      </Space>
      {eff && v ? (
        <Descriptions column={1} size="small" bordered style={{ maxWidth: 720 }}>
          <Descriptions.Item label={t("mindpool.dept.name")}>{eff.department || "—"}</Descriptions.Item>
          <Descriptions.Item label={t("mindpool.dept.models")}>
            {v.models.join("、") || "—"} <SourceTag source={eff.sources.models} />
          </Descriptions.Item>
          <Descriptions.Item label={t("mindpool.dept.defaultModel")}>
            {v.default_model || "—"} <SourceTag source={eff.sources.default_model} />
          </Descriptions.Item>
          <Descriptions.Item label={t("mindpool.dept.dailyQuota")}>
            {quota(v.daily_token_quota)} <SourceTag source={eff.sources.daily_token_quota} />
          </Descriptions.Item>
          <Descriptions.Item label={t("mindpool.dept.callsPerMinute")}>
            {quota(v.calls_per_minute)} <SourceTag source={eff.sources.calls_per_minute} />
          </Descriptions.Item>
          <Descriptions.Item label={t("mindpool.dept.approvalTools")}>
            {v.approval_tools.join("、") || "—"} <SourceTag source={eff.sources.approval_tools} />
          </Descriptions.Item>
          {mode === "work" ? (
            <Descriptions.Item label={t("mindpool.dept.connectors")}>
              {v.connector_access === "listed" ? v.connectors.join("、") || t("mindpool.rules.noneAllowed") : t("mindpool.rules.all")}{" "}
              <SourceTag source={eff.sources.connector_access} />
            </Descriptions.Item>
          ) : null}
        </Descriptions>
      ) : null}
    </>
  );
}

export default function ExceptionsPanel({ view }: { view: DepartmentsView }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [rows, setRows] = useState<PersonExceptionRow[]>([]);
  const [editing, setEditing] = useState<number | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [draft, setDraft] = useState<PersonException>(EMPTY);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setRows((await serverApi.exceptions()).exceptions);
    } catch (err) {
      message.error(text(err));
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const open = (row?: PersonExceptionRow) => {
    setIsNew(!row);
    setEditing(row ? row.user_id : -1);
    setDraft(row ? { note: row.note, until: row.until, work: row.work, personal: row.personal } : EMPTY);
  };
  const save = async () => {
    if (editing === null || editing < 0) {
      message.warning(t("mindpool.exception.pickPerson"));
      return;
    }
    setSaving(true);
    try {
      setRows((await serverApi.saveException(editing, draft)).exceptions);
      message.success(t("mindpool.dept.saved"));
      setEditing(null);
    } catch (err) {
      message.error(text(err));
    } finally {
      setSaving(false);
    }
  };
  const drop = async (userId: number) => {
    try {
      setRows((await serverApi.dropException(userId)).exceptions);
    } catch (err) {
      message.error(text(err));
    }
  };
  const short = (c: string) => t(`mindpool.dept.${c}`).replace(/\s*[（(].*[）)]/, "");

  return (
    <>
      <Typography.Title level={5} style={{ marginTop: 24 }}>
        {t("mindpool.exception.title")}
      </Typography.Title>
      <Typography.Paragraph type="secondary">{t("mindpool.exception.hint")}</Typography.Paragraph>
      <Button style={{ marginBottom: 12 }} onClick={() => open()}>
        {t("mindpool.exception.add")}
      </Button>
      <Table<PersonExceptionRow>
        rowKey="user_id"
        size="small"
        pagination={false}
        dataSource={rows}
        locale={{ emptyText: t("mindpool.exception.empty") }}
        columns={[
          { title: t("mindpool.exception.person"), dataIndex: "label" },
          {
            title: t("mindpool.dept.own"),
            key: "own",
            render: (_: unknown, r) =>
              [
                ...changes(r.work).map((c) => `${t("mindpool.dept.work")} · ${short(c)}`),
                ...changes(r.personal).map((c) => `${t("mindpool.dept.personal")} · ${short(c)}`),
              ].map((x) => <Tag key={x}>{x}</Tag>),
          },
          { title: t("mindpool.exception.note"), dataIndex: "note" },
          {
            title: t("mindpool.exception.until"),
            key: "until",
            render: (_: unknown, r) => (
              <>
                {r.until || t("mindpool.exception.noEnd")}{" "}
                {r.active ? null : <Tag>{t("mindpool.exception.expired")}</Tag>}
              </>
            ),
          },
          {
            title: "",
            key: "act",
            width: 160,
            render: (_: unknown, r) => (
              <Space size={4}>
                <Button size="small" onClick={() => open(r)}>
                  {t("mindpool.dept.edit")}
                </Button>
                <Popconfirm title={t("mindpool.exception.dropConfirm", { name: r.label })} onConfirm={() => void drop(r.user_id)}>
                  <Button size="small" type="text" danger>
                    {t("mindpool.exception.drop")}
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <EffectiveLookup view={view} />
      <Drawer
        open={editing !== null}
        width={560}
        destroyOnClose
        title={isNew ? t("mindpool.exception.add") : rows.find((r) => r.user_id === editing)?.label}
        onClose={() => setEditing(null)}
        extra={
          <Button type="primary" loading={saving} onClick={() => void save()}>
            {t("mindpool.dept.save")}
          </Button>
        }
      >
        <Form layout="vertical">
          {isNew ? (
            <Form.Item label={t("mindpool.exception.person")}>
              <Select
                showSearch
                optionFilterProp="label"
                value={editing !== null && editing >= 0 ? editing : undefined}
                onChange={(id: number) => setEditing(id)}
                options={view.users
                  .filter((u) => !rows.some((r) => r.user_id === u.id))
                  .map((u) => ({ value: u.id, label: u.label }))}
              />
            </Form.Item>
          ) : null}
          <Form.Item label={t("mindpool.exception.note")} extra={t("mindpool.exception.noteHint")}>
            <Input maxLength={200} value={draft.note} onChange={(e) => setDraft({ ...draft, note: e.target.value })} />
          </Form.Item>
          <Form.Item label={t("mindpool.exception.until")} extra={t("mindpool.exception.untilHint")}>
            <Input
              style={{ width: 200 }}
              placeholder="2027-03-31"
              value={draft.until}
              onChange={(e) => setDraft({ ...draft, until: e.target.value.trim() })}
            />
          </Form.Item>
          <Typography.Title level={5}>{t("mindpool.dept.work")}</Typography.Title>
          <OverrideFields view={view} work value={draft.work} onChange={(work) => setDraft({ ...draft, work })} />
          <Typography.Title level={5}>{t("mindpool.dept.personal")}</Typography.Title>
          <OverrideFields
            view={view}
            work={false}
            value={draft.personal}
            onChange={(personal) => setDraft({ ...draft, personal })}
          />
        </Form>
      </Drawer>
    </>
  );
}
