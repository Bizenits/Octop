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
import { cachedRole } from "../mindpool/role";
import "../i18n";
import ClientCatalogCard from "../Catalog/ClientCatalogCard";
import ShareSkillsCard from "../Ops/ShareSkillsCard";
import StatusBar from "./StatusBar";
import { useWorkStatus } from "./useWorkStatus";
import ShareSwitch from "../Live/ShareSwitch";
import styles from "./work.module.less";
import { SourceTag } from "../Departments/ExceptionsPanel";

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function WorkModePage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const { status, reload } = useWorkStatus();
  const [server, setServer] = useState("");
  const [busy, setBusy] = useState(false);
  const [editServer, setEditServer] = useState(false);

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
  const needsSignIn = s === "not_enrolled" || s === "locked" || s === "upgrade_required";
  // An address set by the installer (MINDPOOL_SERVER_URL) cannot be changed here.
  const serverEditable = !status?.server_locked;
  // The client also starts a sign-in by itself at launch; only show "waiting"
  // once the employee has clicked the button here.
  const [started, setStarted] = useState(false);
  const signIn = () => {
    setStarted(true);
    return workApi.enroll({ sso: true, open_browser: true });
  };
  const waiting = s === "pending" && !!pending?.sso && started;
  const personal = status?.role === "personal" || cachedRole() === "personal";
  // A tag only where the setting is not the company's own.
  const Source = ({ of }: { of: string }) => {
    const src = status?.policy?.sources?.[of];
    return src && src.kind !== "company" ? <SourceTag source={src} /> : null;
  };
  const head = personal ? "mindpool.personal" : "mindpool.work";
  return (
    <PageShell title={t(`${head}.title`)} subtitle={t(`${head}.subtitle`)}>
      <StatusBar status={status} />
      <div style={{ height: 16 }} />

      {s === "unconfigured" || !status?.server_url || editServer ? (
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
              onClick={() =>
                run(async () => {
                  await workApi.setServer(server.trim());
                  setEditServer(false);
                })
              }
            >
              {t("mindpool.work.connect")}
            </Button>
          </div>
        </div>
      ) : null}

      {status?.server_url && !editServer && (needsSignIn || (s === "pending" && pending?.sso)) ? (
        <div className={styles.card} data-testid="mindpool-sso">
          <h3 className={styles.title}>
            {needsSignIn && s !== "not_enrolled" ? t(`mindpool.work.status.${s}`) : t("mindpool.work.ssoTitle")}
          </h3>
          {needsSignIn && status?.last_error ? (
            <p className={styles.muted}>{status.last_error}</p>
          ) : null}
          <p className={styles.muted}>{t("mindpool.work.ssoHint")}</p>
          {waiting && pending ? (
            <>
              <p className={styles.title} style={{ fontWeight: 500 }}>
                {t("mindpool.work.ssoWaiting")}
              </p>
              <div className={styles.row}>
                <Button href={pending.verification_url} target="_blank">
                  {t("mindpool.work.ssoNoBrowser")}
                </Button>
                <Button type="link" loading={busy} onClick={() => run(() => signIn())}>
                  {t("mindpool.work.ssoRetry")}
                </Button>
              </div>
            </>
          ) : (
            <Button type="primary" size="large" loading={busy} onClick={() => run(() => signIn())}>
              {t("mindpool.work.ssoButton")}
            </Button>
          )}
          <div className={styles.row} style={{ marginTop: 16 }}>
            <Button
              type="link"
              size="small"
              style={{ paddingLeft: 0 }}
              onClick={() => run(() => workApi.enroll({ sso: false }))}
            >
              {t("mindpool.work.otherDevice")}
            </Button>
            {serverEditable ? (
              <Button type="link" size="small" onClick={() => setEditServer(true)}>
                {t("mindpool.work.changeServer")}
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}

      {s === "pending" && pending && !pending.sso ? (
        <div className={styles.card}>
          <h3 className={styles.title}>{t("mindpool.work.enrollTitle")}</h3>
          <p className={styles.muted}>{t("mindpool.work.otherDeviceHint")}</p>
          <div className={styles.code}>{pending.user_code}</div>
          <div className={styles.row}>
            <Typography.Text type="secondary" copyable={{ text: pending.verification_url }}>
              {pending.verification_url}
            </Typography.Text>
          </div>
          <p className={styles.muted} style={{ marginTop: 12 }}>
            {t("mindpool.work.expiresAt", {
              time: dayjs.unix(pending.expires_at).format("HH:mm"),
            })}
          </p>
          <Button type="link" style={{ paddingLeft: 0 }} loading={busy} onClick={() => run(() => signIn())}>
            {t("mindpool.work.useSso")}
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
            {status.policy.department ? (
              <Descriptions.Item label={t("mindpool.dept.name")}>{status.policy.department}</Descriptions.Item>
            ) : null}
            <Descriptions.Item label={t("mindpool.work.models")}>
              {status.policy.models.join("、") || "—"} <Source of="models" />
            </Descriptions.Item>
            <Descriptions.Item label={t("mindpool.work.quota")}>
              {status.policy.daily_token_quota
                ? status.policy.daily_token_quota.toLocaleString()
                : t("mindpool.work.noLimit")}{" "}
              <Source of="daily_token_quota" />
            </Descriptions.Item>
            {status.policy.calls_per_minute ? (
              <Descriptions.Item label={t("mindpool.dept.callsPerMinute")}>
                {status.policy.calls_per_minute} <Source of="calls_per_minute" />
              </Descriptions.Item>
            ) : null}
            {personal ? (
              <>
                <Descriptions.Item label={t("mindpool.personal.usage")}>
                  {status.policy.upload_records
                    ? t("mindpool.personal.usageAndRecords", {
                        level: t(`mindpool.work.record.${status.policy.record_level}`),
                      })
                    : t("mindpool.personal.usageOnly")}
                </Descriptions.Item>
                <Descriptions.Item label={t("mindpool.personal.ownKeys")}>
                  {status.policy.own_keys ? t("mindpool.personal.ownKeysYes") : t("mindpool.personal.ownKeysNo")}
                </Descriptions.Item>
              </>
            ) : (
              <>
                <Descriptions.Item label={t("mindpool.work.recordLevel")}>
                  {t(`mindpool.work.record.${status.policy.record_level}`)}
                </Descriptions.Item>
                <Descriptions.Item label={t("mindpool.dept.connectors")}>
                  {status.policy.connectors
                    ? status.policy.connectors.join("、") || t("mindpool.rules.noneAllowed")
                    : t("mindpool.rules.all")}
                </Descriptions.Item>
                <Descriptions.Item label={t("mindpool.rules.guard")}>
                  {t(`mindpool.rules.guardOptions.${status.policy.command_guard ?? "warn"}`)}
                </Descriptions.Item>
              </>
            )}
            <Descriptions.Item label={t("mindpool.work.lastSync")}>
              {status.last_sync_at
                ? dayjs.unix(status.last_sync_at).format("YYYY-MM-DD HH:mm")
                : "—"}
            </Descriptions.Item>
          </Descriptions>
          <p className={styles.muted} hidden={personal && !status.policy.upload_records}>
            {t(`mindpool.work.recordExplainLevel.${status.policy.record_level}`, {
              defaultValue: "",
            })}
            {status.records_sent ? ` ${t("mindpool.work.recordsSent", { count: status.records_sent })}` : ""}
          </p>
          <Button loading={busy} onClick={() => run(() => workApi.sync())}>
            {t("mindpool.work.syncNow")}
          </Button>
        </div>
      ) : null}

      {status && (s === "enrolled" || s === "offline") ? (
        <ClientCatalogCard status={status} onChange={reload} className={styles.card} />
      ) : null}
      {status && s === "enrolled" ? <ShareSkillsCard className={styles.card} /> : null}
      {status && !personal && (s === "enrolled" || s === "offline") ? (
        <div className={styles.card}>
          <ShareSwitch live={status.live} serverUrl={status.server_url} onChange={reload} />
        </div>
      ) : null}
    </PageShell>
  );
}
