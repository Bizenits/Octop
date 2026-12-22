/** Company server: an employee's own work profile. */
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Select, Spin } from "antd";
import PageShell from "@/layouts/PageShell";
import { serverApi, type WorkProfile } from "../mindpool/api";
import ProfileView from "./ProfileView";
import "../i18n";

export default function MyProfilePage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [days, setDays] = useState(30);
  const [p, setP] = useState<WorkProfile | null>(null);
  useEffect(() => {
    serverApi
      .myProfile(days)
      .then(setP)
      .catch((err: unknown) => message.error(err instanceof Error ? err.message : String(err)));
  }, [days, message]);
  return (
    <PageShell title={t("mindpool.insight.myTitle")} subtitle={t("mindpool.insight.mySubtitle")}>
      <Select
        value={days}
        style={{ width: 140, marginBottom: 12 }}
        onChange={setDays}
        options={[7, 30, 90, 365].map((d) => ({ value: d, label: t("mindpool.admin.days", { count: d }) }))}
      />
      {p ? <ProfileView p={p} /> : <Spin />}
    </PageShell>
  );
}
