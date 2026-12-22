/** Company server admin: who holds which duty, and two-step verification of admins. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Button, Popconfirm, Select, Space, Switch, Table, Tag, Typography } from "antd";
import { DUTIES, complianceApi, errorText, type AccessView, type DutySettings } from "./api";
import "../i18n";

export default function AccessTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<AccessView | null>(null);
  const [draft, setDraft] = useState<DutySettings | null>(null);

  const show = (v: AccessView) => {
    setView(v);
    setDraft(v.duties);
  };
  const run = useCallback(
    async (work: () => Promise<AccessView>, done?: string) => {
      try {
        show(await work());
        if (done) message.success(done);
      } catch (err) {
        message.error(errorText(err));
      }
    },
    [message],
  );

  useEffect(() => {
    void run(complianceApi.access);
  }, [run]);

  if (!view || !draft) return null;
  const label = (id: number) => view.people.find((p) => p.id === id)?.label ?? `#${id}`;
  const taken = new Set(DUTIES.flatMap((d) => draft[d]));
  const complete = !draft.enabled || DUTIES.every((d) => draft[d].length);
  const changed = JSON.stringify(draft) !== JSON.stringify(view.duties);
  const isSystem = view.mine.includes("system");
  const save = async () => {
    try {
      const res = await complianceApi.saveDuties(draft);
      message.success(t(res.applied ? "mindpool.dept.companySaved" : "mindpool.compliance.access.proposed"));
      if (res.applied) window.location.reload(); // the page's tabs depend on it
      else show(res);
    } catch (err) {
      message.error(errorText(err));
    }
  };

  return (
    <div style={{ maxWidth: 860 }}>
      <Typography.Title level={5}>{t("mindpool.compliance.access.title")}</Typography.Title>
      <Typography.Paragraph type="secondary">{t("mindpool.compliance.access.explain")}</Typography.Paragraph>
      {view.proposal ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message={t("mindpool.compliance.access.waiting", { name: view.proposal.by_label })}
          description={
            <>
              {view.proposal.duties.enabled
                ? DUTIES.map((d) => (
                    <div key={d}>
                      {t(`mindpool.compliance.duty.${d}`)}：{view.proposal?.duties[d].map(label).join("、")}
                    </div>
                  ))
                : t("mindpool.compliance.access.turnOff")}
              <Space style={{ marginTop: 8 }}>
                <Popconfirm
                  title={t("mindpool.compliance.access.confirmAsk")}
                  onConfirm={() =>
                    void run(() => complianceApi.confirmDuties(view.proposal!.ts), t("mindpool.dept.companySaved"))
                  }
                >
                  <Button type="primary" size="small">
                    {t("mindpool.compliance.access.confirm")}
                  </Button>
                </Popconfirm>
                <Button size="small" onClick={() => void run(complianceApi.dropProposal)}>
                  {t("mindpool.compliance.access.drop")}
                </Button>
              </Space>
            </>
          }
        />
      ) : null}
      <Space style={{ marginBottom: 12 }}>
        <Switch
          aria-label={t("mindpool.compliance.access.enabled")}
          checked={draft.enabled}
          onChange={(enabled) => setDraft({ ...draft, enabled })}
        />
        <span>{t("mindpool.compliance.access.enabled")}</span>
      </Space>
      {DUTIES.map((d) => (
        <div key={d} style={{ marginBottom: 12 }}>
          <Typography.Text strong>{t(`mindpool.compliance.duty.${d}`)}</Typography.Text>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 4 }}>
            {t(`mindpool.compliance.dutyHint.${d}`)}
          </Typography.Paragraph>
          <Select
            mode="multiple"
            optionFilterProp="label"
            style={{ width: "100%" }}
            aria-label={t(`mindpool.compliance.duty.${d}`)}
            disabled={!draft.enabled}
            value={draft[d]}
            onChange={(ids: number[]) => setDraft({ ...draft, [d]: ids })}
            // Only a system admin is an Octop admin, and nobody holds two duties.
            options={view.people
              .filter((p) => draft[d].includes(p.id) || (p.admin === (d === "system") && !taken.has(p.id)))
              .map((p) => ({ value: p.id, label: p.label }))}
          />
        </div>
      ))}
      <Popconfirm title={t("mindpool.compliance.access.saveAsk")} onConfirm={() => void save()} disabled={!changed || !complete}>
        <Button type="primary" disabled={!changed || !complete}>
          {t(view.duties.enabled ? "mindpool.compliance.access.propose" : "mindpool.dept.save")}
        </Button>
      </Popconfirm>
      {complete ? null : (
        <Typography.Text type="warning" style={{ marginLeft: 12 }}>
          {t("mindpool.compliance.access.incomplete")}
        </Typography.Text>
      )}

      <Typography.Title level={5} style={{ marginTop: 32 }}>
        {t("mindpool.compliance.mfa.title")}
      </Typography.Title>
      <Typography.Paragraph type="secondary">{t("mindpool.compliance.mfa.explain")}</Typography.Paragraph>
      <Space style={{ marginBottom: 12 }}>
        <Switch
          aria-label={t("mindpool.compliance.mfa.require")}
          checked={view.mfa.require}
          disabled={!isSystem}
          onChange={(v) => void run(() => complianceApi.saveMfa(v), t("mindpool.dept.companySaved"))}
        />
        <span>{t("mindpool.compliance.mfa.require")}</span>
      </Space>
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={view.people.filter((p) => p.mfa !== null)}
        columns={[
          { title: t("mindpool.compliance.mfa.account"), dataIndex: "label" },
          {
            title: t("mindpool.compliance.mfa.title"),
            key: "mfa",
            render: (_: unknown, p) =>
              p.mfa ? (
                <Tag color="green">{t("mindpool.compliance.mfa.on")}</Tag>
              ) : p.local ? (
                <Tag color="orange">{t("mindpool.compliance.mfa.off")}</Tag>
              ) : (
                t("mindpool.compliance.mfa.company")
              ),
          },
        ]}
      />
    </div>
  );
}
