/** Company server: what a department's manager sees. Every view is logged by the server. */
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Empty, Progress, Space, Spin, Tabs, Typography } from "antd";
import PageShell from "@/layouts/PageShell";
import { PeoplePanel } from "../Insights/InsightsTab";
import { serverApi, type Team } from "../mindpool/api";
import RecordsView from "../WorkRecords/RecordsView";
import "../i18n";

export default function TeamPage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [team, setTeam] = useState<Team | null>(null);

  useEffect(() => {
    serverApi
      .team()
      .then(setTeam)
      .catch((err: unknown) => message.error(err instanceof Error ? err.message : String(err)));
  }, [message]);

  const people = Array.from(
    new Map((team?.departments ?? []).flatMap((d) => d.members).map((m) => [m.id, m])).values(),
  );
  return (
    <PageShell title={t("mindpool.dept.teamTitle")} subtitle={t("mindpool.dept.teamSubtitle")}>
      {!team ? (
        <Spin />
      ) : team.departments.length === 0 ? (
        <Empty description={t("mindpool.dept.teamNone")} />
      ) : (
        <>
          <Space direction="vertical" style={{ marginBottom: 12 }}>
            {team.departments.map((d) => (
              <Space key={d.group_id} wrap>
                <Typography.Text>
                  {t("mindpool.dept.teamUsage", {
                    name: d.name,
                    members: d.members.length,
                    used: d.used_this_month.toLocaleString(),
                  })}
                </Typography.Text>
                {d.monthly_token_quota ? (
                  <>
                    <Typography.Text type="secondary">
                      {t("mindpool.dept.teamQuota", { quota: d.monthly_token_quota.toLocaleString() })}
                    </Typography.Text>
                    <Progress
                      style={{ width: 160 }}
                      size="small"
                      percent={Math.min(100, Math.floor((d.used_this_month * 100) / d.monthly_token_quota))}
                    />
                  </>
                ) : null}
              </Space>
            ))}
          </Space>
          <Tabs
            items={[
              { key: "records", label: t("mindpool.dept.records"), children: <RecordsView scope="team" users={people} /> },
              { key: "profiles", label: t("mindpool.dept.profiles"), children: <PeoplePanel team /> },
            ]}
          />
        </>
      )}
    </PageShell>
  );
}
