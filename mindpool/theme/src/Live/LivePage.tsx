/** Company server: my work computers' running conversations, refreshed every few seconds. */
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, App, Badge, Button, Card, Empty, Popconfirm, Space, Tag, Typography } from "antd";
import dayjs from "dayjs";
import PageShell from "@/layouts/PageShell";
import { liveApi, staleness, type LiveSession, type LiveView } from "./api";
import "../i18n";

const POLL_MS = 3000;
const clock = (v: number) => (v ? dayjs.unix(v).format("HH:mm:ss") : "");

function StepTag({ status }: { status: string }) {
  const { t } = useTranslation();
  const color =
    status === "running" ? "processing" : status === "error" ? "error" : status === "waiting" ? "warning" : "success";
  return <Tag color={color}>{t(`mindpool.live.step.${status}`, { defaultValue: status })}</Tag>;
}

function SessionCard({ s, onStop }: { s: LiveSession; onStop: (s: LiveSession) => void }) {
  const { t } = useTranslation();
  return (
    <Card
      size="small"
      data-testid="mindpool-live-session"
      title={
        <Space>
          {s.running ? <Badge status="processing" /> : <Badge status="default" />}
          <span>{s.title || t("mindpool.live.untitled")}</span>
          {s.project ? <Tag>{s.project}</Tag> : null}
          <Typography.Text type="secondary">{s.device_name}</Typography.Text>
        </Space>
      }
      extra={
        s.running ? (
          s.stopping ? (
            <Tag color="orange">{t("mindpool.live.stopping")}</Tag>
          ) : (
            <Popconfirm title={t("mindpool.live.stopConfirm")} onConfirm={() => onStop(s)}>
              <Button size="small" danger>
                {t("mindpool.live.stop")}
              </Button>
            </Popconfirm>
          )
        ) : (
          <Typography.Text type="secondary">{t("mindpool.live.idle")}</Typography.Text>
        )
      }
    >
      {s.turns.map((turn) => (
        <div key={`${turn.started_at}`} style={{ marginBottom: 12 }}>
          <Typography.Paragraph strong style={{ marginBottom: 4 }}>
            {clock(turn.started_at)} {turn.question}
          </Typography.Paragraph>
          {turn.steps.map((st, i) => (
            <div key={i} style={{ fontSize: 12, marginLeft: 12 }}>
              <StepTag status={st.status} /> {st.tool}{" "}
              <Typography.Text type="secondary" ellipsis style={{ maxWidth: 520 }}>
                {st.args}
              </Typography.Text>
            </div>
          ))}
          {turn.answer ? (
            <Typography.Paragraph style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>
              {turn.answer}
            </Typography.Paragraph>
          ) : null}
        </div>
      ))}
    </Card>
  );
}

export default function LivePage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<LiveView | null>(null);
  const [error, setError] = useState("");
  const timer = useRef<number | null>(null);

  const load = useCallback(async () => {
    try {
      setView(await liveApi.mine());
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void load();
    timer.current = window.setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, POLL_MS);
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, [load]);

  const stop = async (s: LiveSession) => {
    try {
      await liveApi.stop(s.device_id, s.thread_id);
      message.success(t("mindpool.live.stopSent"));
      await load();
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const sharing = (view?.computers ?? []).filter((c) => c.sharing);
  return (
    <PageShell title={t("mindpool.live.title")} subtitle={t("mindpool.live.subtitle")}>
      <Space direction="vertical" style={{ width: "100%" }} size="middle">
        {error ? <Alert type="error" showIcon message={error} /> : null}
        {view && !view.enabled ? <Alert type="info" showIcon message={t("mindpool.live.companyOff")} /> : null}
        {view && view.enabled && !sharing.length ? (
          <Alert type="info" showIcon message={t("mindpool.live.notSharing")} />
        ) : null}
        {view?.computers.length ? (
          <Typography.Text type="secondary">
            {view.computers
              .map((c) => {
                const ago = staleness(c, view.now);
                return c.sharing
                  ? t("mindpool.live.computerOn", { name: c.name })
                  : ago === null
                    ? t("mindpool.live.computerNever", { name: c.name })
                    : t("mindpool.live.computerOff", { name: c.name, time: clock(c.last_push_at) });
              })
              .join("；")}
          </Typography.Text>
        ) : null}
        {view && !view.sessions.length ? <Empty description={t("mindpool.live.none")} /> : null}
        {(view?.sessions ?? []).map((s) => (
          <SessionCard key={`${s.device_id}:${s.thread_id}`} s={s} onStop={(x) => void stop(x)} />
        ))}
        <Typography.Text type="secondary">{t("mindpool.live.privacy")}</Typography.Text>
      </Space>
    </PageShell>
  );
}
