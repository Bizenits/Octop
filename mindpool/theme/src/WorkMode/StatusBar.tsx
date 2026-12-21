/** One-line work-mode status: connected, offline, waiting for approval, locked. */
import { useTranslation } from "react-i18next";
import { Button, Tag, Tooltip } from "antd";
import { useNavigate } from "react-router-dom";
import type { ClientStatus } from "../mindpool/api";
import "../i18n";
import styles from "./work.module.less";

const TONE: Record<string, string> = {
  enrolled: "green",
  offline: "orange",
  pending: "blue",
  not_enrolled: "default",
  unconfigured: "default",
  locked: "red",
  upgrade_required: "red",
};

export default function StatusBar({ status }: { status: ClientStatus | null }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  if (!status) return null;
  const s = status.status;
  const who = status.user?.label;
  return (
    <div className={styles.statusBar}>
      <Tag color={TONE[s] ?? "default"}>{t(`mindpool.work.status.${s}`)}</Tag>
      <span className={styles.statusText}>
        {s === "enrolled" && who
          ? t("mindpool.work.connectedAs", { user: who })
          : s === "pending" && status.pending
            ? status.pending.sso
              ? t("mindpool.work.hint.not_enrolled")
              : t("mindpool.work.pendingHint", { code: status.pending.user_code })
            : status.last_error || t(`mindpool.work.hint.${s}`)}
      </span>
      {s !== "enrolled" ? (
        <Tooltip title={t("mindpool.work.openSettings")}>
          <Button size="small" onClick={() => navigate("/mindpool/work")}>
            {t("mindpool.work.manage")}
          </Button>
        </Tooltip>
      ) : null}
    </div>
  );
}
