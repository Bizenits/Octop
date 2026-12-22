/** Company server: a signed-in employee lets another AI app search company knowledge (OAuth). */
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Alert, Button, Descriptions, Result, Spin } from "antd";
import PageShell from "@/layouts/PageShell";
import { serverApi, type AuthorizeRequest } from "../mindpool/api";
import { clearReturnTo } from "../mindpool/returnTo";
import "../i18n";
import styles from "../WorkMode/work.module.less";

const text = (err: unknown) => (err instanceof Error ? err.message : String(err));

export function requestFrom(params: URLSearchParams): AuthorizeRequest {
  const get = (k: string) => params.get(k) ?? "";
  return {
    client_id: get("client_id"),
    redirect_uri: get("redirect_uri"),
    response_type: get("response_type"),
    code_challenge: get("code_challenge"),
    code_challenge_method: get("code_challenge_method"),
    state: get("state"),
    resource: get("resource"),
  };
}

export default function AuthorizePage() {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const req = useMemo(() => requestFrom(params), [params]);
  const [asked, setAsked] = useState<{ app: string; goes_to: string; user: string } | null>(null);
  const [error, setError] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    clearReturnTo();
    serverApi
      .authorizeRequest(req)
      .then(setAsked)
      .catch((err: unknown) => setError(text(err)));
  }, [req]);

  const decide = async (approve: boolean) => {
    setBusy(true);
    try {
      const { redirect } = await serverApi.authorizeDecide(req, approve);
      setNext(redirect);
      window.location.assign(redirect);
    } catch (err) {
      setError(text(err));
    } finally {
      setBusy(false);
    }
  };

  let body = <Spin />;
  if (error) body = <Result status="warning" title={t("mindpool.knowledge.bad")} subTitle={error} />;
  else if (next)
    body = (
      <Result
        status="success"
        title={t("mindpool.knowledge.back")}
        extra={<a href={next}>{t("mindpool.knowledge.backLink")}</a>}
      />
    );
  else if (asked)
    body = (
      <div className={styles.card}>
        <Descriptions column={1} size="small">
          <Descriptions.Item label={t("mindpool.knowledge.app")}>{asked.app}</Descriptions.Item>
          <Descriptions.Item label={t("mindpool.knowledge.goesTo")}>{asked.goes_to}</Descriptions.Item>
          <Descriptions.Item label={t("mindpool.knowledge.account")}>{asked.user}</Descriptions.Item>
        </Descriptions>
        <p className={styles.muted}>{t("mindpool.knowledge.can")}</p>
        <Alert type="warning" showIcon message={t("mindpool.knowledge.nameWarning")} style={{ marginBottom: 16 }} />
        <div className={styles.row}>
          <Button type="primary" loading={busy} onClick={() => void decide(true)}>
            {t("mindpool.knowledge.allow")}
          </Button>
          <Button loading={busy} onClick={() => void decide(false)}>
            {t("mindpool.knowledge.deny")}
          </Button>
        </div>
      </div>
    );
  return <PageShell title={t("mindpool.knowledge.authorizeTitle")}>{body}</PageShell>;
}
