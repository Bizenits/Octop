/**
 * Mindpool task workbench: hand tasks to an expert, watch progress, and
 * collect deliverables. Built on upstream APIs only.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { App, Badge, Button, Empty, Input, Tag, Tooltip } from "antd";
import {
  CheckCircle2,
  Download,
  FileText,
  Hourglass,
  Loader2,
  RefreshCw,
  Send,
} from "lucide-react";
import dayjs from "dayjs";
import PageShell from "@/layouts/PageShell";
import { useAgent, selectEnabledExperts } from "@/context/AgentContext";
import { octopThreadsApi, type OctopThread } from "@/api/modules/octopThreads";
import { requestBlob } from "@/api/request";
import { saveBlobAsFile } from "@/utils/saveBlobAsFile";
import "../i18n";
import { submitTask } from "./submitTask";
import {
  collectDeliverables,
  groupByStatus,
  toMillis,
  toTaskCards,
  type Deliverable,
  type TaskCard,
  type TaskStatus,
} from "./taskModel";
import styles from "./index.module.less";

const POLL_ACTIVE_MS = 4_000;
const POLL_IDLE_MS = 15_000;
const TEMPLATE_KEYS = ["weekly", "minutes", "research", "data", "email"];
const STATUS_ORDER: TaskStatus[] = ["waiting", "running", "done"];

function errorText(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}

function StatusIcon({ status }: { status: TaskStatus }) {
  if (status === "running")
    return <Loader2 size={14} className={styles.spin} />;
  if (status === "waiting") return <Hourglass size={14} />;
  return <CheckCircle2 size={14} />;
}

export default function TaskWorkbenchPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const { agents, activeAgentId } = useAgent();
  const enabled = useMemo(
    () => selectEnabledExperts(agents, activeAgentId),
    [agents, activeAgentId],
  );
  const agentId =
    activeAgentId && enabled.some((a) => a.agent_id === activeAgentId)
      ? activeAgentId
      : enabled[0]?.agent_id ?? null;

  const [draft, setDraft] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [threads, setThreads] = useState<OctopThread[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const timer = useRef<number | null>(null);

  const load = useCallback(async () => {
    if (!agentId) {
      setThreads([]);
      return;
    }
    setLoading(true);
    try {
      const list = await octopThreadsApi.list(agentId, 100);
      setThreads(list);
      setLoadError(null);
    } catch (err) {
      setLoadError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, [agentId]);

  const cards = useMemo(
    () => (agentId ? toTaskCards(agentId, threads) : []),
    [agentId, threads],
  );
  const groups = useMemo(() => groupByStatus(cards), [cards]);
  const deliverables = useMemo(
    () => (agentId ? collectDeliverables(agentId, threads) : []),
    [agentId, threads],
  );
  const hasActive = groups.running.length > 0;

  // Poll faster while something is running.
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    if (timer.current) window.clearInterval(timer.current);
    timer.current = window.setInterval(
      () => void load(),
      hasActive ? POLL_ACTIVE_MS : POLL_IDLE_MS,
    );
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, [load, hasActive]);

  const handleSubmit = async () => {
    if (!agentId || !draft.trim() || submitting) return;
    setSubmitting(true);
    try {
      await submitTask(agentId, draft);
      setDraft("");
      message.success(t("mindpool.home.submitted"));
      await load();
    } catch (err) {
      message.error(
        t("mindpool.home.submitFailed", { reason: errorText(err) }),
      );
    } finally {
      setSubmitting(false);
    }
  };

  const openTask = (card: TaskCard) => {
    navigate(
      `/chat/${encodeURIComponent(card.agentId)}/${encodeURIComponent(
        card.threadId,
      )}`,
    );
  };

  const download = async (item: Deliverable) => {
    try {
      const blob = await requestBlob(
        `/agents/${encodeURIComponent(
          item.agentId,
        )}/workspace/download?path=${encodeURIComponent(item.path)}`,
      );
      await saveBlobAsFile(blob, item.name);
    } catch (err) {
      message.error(
        t("mindpool.home.downloadFailed", { reason: errorText(err) }),
      );
    }
  };

  const when = (ts: number) => {
    const ms = toMillis(ts);
    if (Date.now() - ms < 60_000) return t("mindpool.home.justNow");
    return dayjs(ms).format("MM-DD HH:mm");
  };

  return (
    <PageShell
      title={t("mindpool.nav.home")}
      subtitle={t("mindpool.home.subtitle")}
      agentScoped
      actions={
        <Button
          icon={<RefreshCw size={14} />}
          loading={loading}
          onClick={() => void load()}
        >
          {t("mindpool.home.refresh")}
        </Button>
      }
    >
      <div className={styles.layout}>
        <div className={styles.main}>
          <section className={styles.composer}>
            <h2 className={styles.heading}>{t("mindpool.home.title")}</h2>
            {agentId ? null : (
              <div className={styles.notice}>{t("mindpool.home.noExpert")}</div>
            )}
            <Input.TextArea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={t("mindpool.home.placeholder")}
              autoSize={{ minRows: 3, maxRows: 10 }}
              disabled={!agentId || submitting}
              onPressEnter={(e) => {
                if ((e.metaKey || e.ctrlKey) && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  void handleSubmit();
                }
              }}
            />
            <div className={styles.composerFooter}>
              <div className={styles.templates}>
                <span className={styles.label}>
                  {t("mindpool.home.templates")}
                </span>
                {TEMPLATE_KEYS.map((key) => (
                  <Tag.CheckableTag
                    key={key}
                    checked={false}
                    onChange={() =>
                      setDraft(t(`mindpool.templates.${key}.prompt`))
                    }
                  >
                    {t(`mindpool.templates.${key}.label`)}
                  </Tag.CheckableTag>
                ))}
              </div>
              <Tooltip title="Ctrl / ⌘ + Enter">
                <Button
                  type="primary"
                  icon={<Send size={14} />}
                  loading={submitting}
                  disabled={!agentId || !draft.trim()}
                  onClick={() => void handleSubmit()}
                >
                  {submitting
                    ? t("mindpool.home.submitting")
                    : t("mindpool.home.submit")}
                </Button>
              </Tooltip>
            </div>
          </section>

          <section className={styles.board}>
            <h3 className={styles.sectionTitle}>{t("mindpool.home.board")}</h3>
            {loadError ? (
              <div className={styles.notice}>
                {t("mindpool.home.loadFailed", { reason: loadError })}
              </div>
            ) : null}
            {cards.length === 0 && !loadError ? (
              <Empty description={t("mindpool.home.empty")} />
            ) : (
              <div className={styles.columns}>
                {STATUS_ORDER.map((status) => (
                  <div key={status} className={styles.column}>
                    <div className={styles.columnHeader}>
                      <StatusIcon status={status} />
                      <span>{t(`mindpool.home.columns.${status}`)}</span>
                      <Badge
                        count={groups[status].length}
                        showZero
                        color="var(--fn-text-tertiary)"
                      />
                    </div>
                    {groups[status].map((card) => (
                      <button
                        type="button"
                        key={card.threadId}
                        className={`${styles.card} ${styles[status]}`}
                        onClick={() => openTask(card)}
                      >
                        <div className={styles.cardTitle}>
                          {card.unread > 0 ? (
                            <Badge dot className={styles.dot} />
                          ) : null}
                          {card.title || t("mindpool.home.untitled")}
                        </div>
                        <div className={styles.cardMeta}>
                          <span>{when(card.lastActive)}</span>
                          {card.files.length > 0 ? (
                            <span>
                              <FileText size={12} />{" "}
                              {t("mindpool.home.filesCount", {
                                count: card.files.length,
                              })}
                            </span>
                          ) : null}
                          <span className={styles.open}>
                            {t("mindpool.home.open")} →
                          </span>
                        </div>
                      </button>
                    ))}
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        <aside className={styles.side}>
          <h3 className={styles.sectionTitle}>
            {t("mindpool.home.deliverables")}
          </h3>
          {deliverables.length === 0 ? (
            <div className={styles.sideEmpty}>
              {t("mindpool.home.noDeliverables")}
            </div>
          ) : (
            <ul className={styles.files}>
              {deliverables.map((item) => (
                <li
                  key={`${item.agentId}:${item.path}`}
                  className={styles.file}
                >
                  <FileText size={16} className={styles.fileIcon} />
                  <div className={styles.fileBody}>
                    <div className={styles.fileName} title={item.path}>
                      {item.name}
                    </div>
                    <div className={styles.fileMeta}>
                      {t("mindpool.home.fromTask", {
                        title: item.taskTitle || t("mindpool.home.untitled"),
                      })}
                    </div>
                  </div>
                  <Tooltip title={t("mindpool.home.download")}>
                    <Button
                      type="text"
                      size="small"
                      icon={<Download size={14} />}
                      onClick={() => void download(item)}
                    />
                  </Tooltip>
                </li>
              ))}
            </ul>
          )}
        </aside>
      </div>
    </PageShell>
  );
}
