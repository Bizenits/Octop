/**
 * Work mode on this computer: company server address, enrollment code, and
 * the policy the company pushed down.
 */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Descriptions, Input, Typography } from "antd";
import dayjs from "dayjs";
import PageShell from "@/layouts/PageShell";
import { workApi } from "../mindpool/api";
import "../i18n";
import StatusBar from "./StatusBar";
import { useWorkStatus } from "./useWorkStatus";
import styles from "./work.module.less";

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function WorkModePage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const { status, reload } = useWorkStatus();
  const [server, setServer] = useState("");
  const [busy, setBusy] = useState(false);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await fn();
      await reload();
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const s = status?.status;
  const pending = status?.pending;
  return (
    <PageShell title={t("mindpool.work.title")} subtitle={t("mindpool.work.subtitle")}>
      <StatusBar status={status} />
      <div style={{ height: 16 }} />

      {s === "unconfigured" || !status?.server_url ? (
        <div className={styles.card}>
          <h3 className={styles.title}>{t("mindpool.work.serverTitle")}</h3>
          <p className={styles.muted}>{t("mindpool.work.serverHint")}</p>
          <div className={styles.row}>
            <Input
              style={{ maxWidth: 420 }}
              placeholder="https://ai.example.com"
              value={server}
              onChange={(e) => setServer(e.target.value)}
            />
            <Button
              type="primary"
              loading={busy}
              disabled={!server.trim()}
              onClick={() => run(() => workApi.setServer(server.trim()))}
            >
              {t("mindpool.work.connect")}
            </Button>
          </div>
        </div>
      ) : null}

      {s === "pending" && pending ? (
        <div className={styles.card}>
          <h3 className={styles.title}>{t("mindpool.work.enrollTitle")}</h3>
          <p className={styles.muted}>{t("mindpool.work.enrollSteps")}</p>
          <div className={styles.code}>{pending.user_code}</div>
          <div className={styles.row}>
            <Button type="primary" href={pending.verification_url} target="_blank">
              {t("mindpool.work.openApprove")}
            </Button>
            <Typography.Text type="secondary" copyable={{ text: pending.verification_url }}>
              {pending.verification_url}
            </Typography.Text>
          </div>
          <p className={styles.muted} style={{ marginTop: 12 }}>
            {t("mindpool.work.expiresAt", {
              time: dayjs.unix(pending.expires_at).format("HH:mm"),
            })}
          </p>
        </div>
      ) : null}

      {s === "not_enrolled" || s === "locked" || s === "upgrade_required" ? (
        <div className={styles.card}>
          <h3 className={styles.title}>{t(`mindpool.work.status.${s}`)}</h3>
          <p className={styles.muted}>{status?.last_error || t(`mindpool.work.hint.${s}`)}</p>
          <Button type="primary" loading={busy} onClick={() => run(() => workApi.enroll())}>
            {t("mindpool.work.getCode")}
          </Button>
        </div>
      ) : null}

      {status?.policy && (s === "enrolled" || s === "offline") ? (
        <div className={styles.card}>
          <h3 className={styles.title}>{t("mindpool.work.policyTitle")}</h3>
          <Descriptions column={1} size="small">
            <Descriptions.Item label={t("mindpool.work.server")}>
              {status.server_url}
            </Descriptions.Item>
            <Descriptions.Item label={t("mindpool.work.account")}>
              {status.user?.label}
            </Descriptions.Item>
            <Descriptions.Item label={t("mindpool.work.models")}>
              {status.policy.models.join("、") || "—"}
            </Descriptions.Item>
            <Descriptions.Item label={t("mindpool.work.quota")}>
              {status.policy.daily_token_quota
                ? status.policy.daily_token_quota.toLocaleString()
                : t("mindpool.work.noLimit")}
            </Descriptions.Item>
            <Descriptions.Item label={t("mindpool.work.recordLevel")}>
              {t(`mindpool.work.record.${status.policy.record_level}`)}
            </Descriptions.Item>
            <Descriptions.Item label={t("mindpool.work.lastSync")}>
              {status.last_sync_at
                ? dayjs.unix(status.last_sync_at).format("YYYY-MM-DD HH:mm")
                : "—"}
            </Descriptions.Item>
          </Descriptions>
          <p className={styles.muted}>{t("mindpool.work.recordExplain")}</p>
          <Button loading={busy} onClick={() => run(() => workApi.sync())}>
            {t("mindpool.work.syncNow")}
          </Button>
        </div>
      ) : null}
    </PageShell>
  );
}
