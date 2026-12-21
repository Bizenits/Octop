/** Company server: a signed-in employee approves a computer for work mode. */
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { App, Button, Descriptions, Input, Result } from "antd";
import PageShell from "@/layouts/PageShell";
import { serverApi, type EnrollLookup } from "../mindpool/api";
import { clearReturnTo } from "../mindpool/returnTo";
import "../i18n";
import styles from "../WorkMode/work.module.less";

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function EnrollPage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [params] = useSearchParams();
  const [code, setCode] = useState(params.get("code") ?? "");
  const [found, setFound] = useState<EnrollLookup | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const lookup = async (c: string) => {
    if (!c.trim()) return;
    setBusy(true);
    try {
      setFound(await serverApi.lookup(c.trim()));
      setDone(null);
    } catch (err) {
      setFound(null);
      message.error(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    clearReturnTo();
    const c = params.get("code");
    if (c) void lookup(c);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const decide = async (approve: boolean) => {
    if (!found) return;
    setBusy(true);
    try {
      const res = await serverApi.decide(found.user_code, approve);
      setDone(res.status);
      // Signed-in from the client's own browser: hand the browser back to it.
      if (res.redirect) window.location.assign(res.redirect);
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  if (done) {
    return (
      <PageShell title={t("mindpool.enroll.title")}>
        <Result
          status={done === "approved" ? "success" : "info"}
          title={
            done === "approved" && found?.sso
              ? t("mindpool.enroll.backHome")
              : t(`mindpool.enroll.done.${done}`, { defaultValue: done })
          }
          subTitle={
            done === "approved"
              ? t(found?.sso ? "mindpool.enroll.backHomeHint" : "mindpool.enroll.backToComputer")
              : undefined
          }
        />
      </PageShell>
    );
  }

  return (
    <PageShell title={t("mindpool.enroll.title")} subtitle={t("mindpool.enroll.subtitle")}>
      <div className={styles.card}>
        <div className={styles.row}>
          <Input
            style={{ maxWidth: 220 }}
            value={code}
            placeholder="ABCD-2345"
            onChange={(e) => setCode(e.target.value.toUpperCase())}
            onPressEnter={() => void lookup(code)}
          />
          <Button loading={busy} onClick={() => void lookup(code)}>
            {t("mindpool.enroll.lookup")}
          </Button>
        </div>
      </div>
      {found ? (
        <div className={styles.card}>
          <Descriptions column={1} size="small">
            <Descriptions.Item label={t("mindpool.enroll.computer")}>
              {found.device.name || "—"}
            </Descriptions.Item>
            <Descriptions.Item label={t("mindpool.enroll.system")}>
              {found.device.os || "—"}
            </Descriptions.Item>
            <Descriptions.Item label={t("mindpool.enroll.version")}>
              {found.device.client_version || "—"}
            </Descriptions.Item>
            <Descriptions.Item label={t("mindpool.enroll.status")}>
              {t(`mindpool.enroll.state.${found.status}`, { defaultValue: found.status })}
            </Descriptions.Item>
          </Descriptions>
          {found.status === "pending" ? (
            <>
              {found.sso ? <h3 className={styles.title}>{t("mindpool.enroll.ssoTitle")}</h3> : null}
              <p className={styles.muted}>
                {t(found.sso ? "mindpool.enroll.ssoConfirm" : "mindpool.enroll.confirm", {
                  user: found.you.label,
                })}
              </p>
              <div className={styles.row}>
                <Button type="primary" loading={busy} onClick={() => void decide(true)}>
                  {t(found.sso ? "mindpool.enroll.allow" : "mindpool.enroll.approve")}
                </Button>
                <Button danger loading={busy} onClick={() => void decide(false)}>
                  {t("mindpool.enroll.deny")}
                </Button>
              </div>
            </>
          ) : null}
        </div>
      ) : null}
    </PageShell>
  );
}
