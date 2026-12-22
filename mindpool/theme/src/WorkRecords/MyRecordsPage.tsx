/** Company server: an employee's own work records. */
import { useTranslation } from "react-i18next";
import PageShell from "@/layouts/PageShell";
import RecordsView from "./RecordsView";
import "../i18n";

export default function MyRecordsPage() {
  const { t } = useTranslation();
  return (
    <PageShell title={t("mindpool.records.myTitle")} subtitle={t("mindpool.records.mySubtitle")}>
      <RecordsView admin={false} />
    </PageShell>
  );
}
