/**
 * Folder projects: left, the project list; middle, what the AI sees in the
 * folder and the conversations; right, results, changes and undo.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { App, Button, Empty, Input, Popconfirm, Select, Tag, Tooltip } from "antd";
import { AlertTriangle, FolderPlus, RefreshCw, Send } from "lucide-react";
import dayjs from "dayjs";
import PageShell from "@/layouts/PageShell";
import { octopThreadsApi, type OctopThread } from "@/api/modules/octopThreads";
import { workApi, type Project, type ResultFile, type Turn } from "../mindpool/api";
import ImportMinute from "../Minutes/ImportMinute";
import "../i18n";
import { submitTask } from "../TaskWorkbench/submitTask";
import { toTaskCards } from "../TaskWorkbench/taskModel";
import StatusBar from "../WorkMode/StatusBar";
import { canStartTurn, useWorkStatus } from "../WorkMode/useWorkStatus";
import FolderPicker from "./FolderPicker";
import RightPanel, { formatSize } from "./RightPanel";
import styles from "./projects.module.less";

const POLL_MS = 5_000;

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function ProjectsPage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const navigate = useNavigate();
  const { projectId } = useParams();
  const { status } = useWorkStatus();
  const [projects, setProjects] = useState<Project[]>([]);
  const [current, setCurrent] = useState<Project | null>(null);
  const [threads, setThreads] = useState<OctopThread[]>([]);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [results, setResults] = useState<ResultFile[]>([]);
  const [picking, setPicking] = useState(false);
  const [creating, setCreating] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);

  const loadProjects = useCallback(async () => {
    try {
      setProjects(await workApi.projects());
    } catch (err) {
      message.error(errorText(err));
    }
  }, [message]);

  const selectedId = projectId ?? projects[0]?.project_id ?? null;

  const loadCurrent = useCallback(
    async (refresh = false) => {
      if (!selectedId) {
        setCurrent(null);
        return;
      }
      try {
        const p = await workApi.project(selectedId, refresh);
        setCurrent(p);
        const [th, tu, re] = await Promise.all([
          octopThreadsApi.list(p.agent_id, 50).catch(() => [] as OctopThread[]),
          workApi.turns(selectedId).catch(() => [] as Turn[]),
          workApi.results(selectedId).catch(() => [] as ResultFile[]),
        ]);
        setThreads(th);
        setTurns(tu);
        setResults(re);
      } catch (err) {
        message.error(errorText(err));
      }
    },
    [selectedId, message],
  );

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);
  useEffect(() => {
    void loadCurrent();
    const timer = window.setInterval(() => void loadCurrent(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [loadCurrent]);

  const create = async (path: string, name: string) => {
    setCreating(true);
    try {
      const p = await workApi.createProject(path, name);
      setPicking(false);
      if (p.duplicate) message.info(t("mindpool.projects.duplicate", { name: p.name }));
      await loadProjects();
      navigate(`/projects/${p.project_id}`);
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setCreating(false);
    }
  };

  const remove = async () => {
    if (!current) return;
    try {
      await workApi.removeProject(current.project_id);
      await loadProjects();
      navigate("/projects");
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const send = async () => {
    if (!current || !draft.trim() || sending) return;
    setSending(true);
    try {
      const { threadId } = await submitTask(current.agent_id, draft);
      setDraft("");
      navigate(`/chat/${encodeURIComponent(current.agent_id)}/${encodeURIComponent(threadId)}`);
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setSending(false);
    }
  };

  const chooseModel = async (model: string) => {
    if (!current) return;
    try {
      await workApi.setProjectModel(current.project_id, model);
      await loadCurrent();
      message.success(t("mindpool.projectModel.saved"));
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };

  const cards = useMemo(
    () => (current ? toTaskCards(current.agent_id, threads) : []),
    [current, threads],
  );
  const online = canStartTurn(status);
  const ov = current?.overview;
  const topDirs = ov?.entries.filter((e) => e.type === "dir" && e.depth === 1) ?? [];

  return (
    <PageShell title={t("mindpool.projects.title")} subtitle={t("mindpool.projects.subtitle")}>
      <StatusBar status={status} />
      <div className={styles.layout}>
        <aside className={styles.left}>
          <Button
            type="primary"
            block
            icon={<FolderPlus size={16} />}
            onClick={() => setPicking(true)}
          >
            {t("mindpool.projects.new")}
          </Button>
          <div className={styles.projectList}>
            {projects.map((p) => (
              <button
                type="button"
                key={p.project_id}
                className={`${styles.projectItem} ${p.project_id === selectedId ? styles.active : ""}`}
                onClick={() => navigate(`/projects/${p.project_id}`)}
              >
                <span className={styles.projectName}>
                  {p.name}
                  {!p.folder_exists ? <AlertTriangle size={12} /> : null}
                </span>
                <span className={styles.projectPath}>{p.path}</span>
              </button>
            ))}
            {!projects.length ? (
              <p className={styles.muted}>{t("mindpool.projects.emptyList")}</p>
            ) : null}
          </div>
        </aside>

        <main className={styles.middle}>
          {!current ? (
            <div className={styles.box}>
              <Empty description={t("mindpool.projects.emptyHint")}>
                <Button type="primary" onClick={() => setPicking(true)}>
                  {t("mindpool.projects.new")}
                </Button>
              </Empty>
            </div>
          ) : (
            <>
              <div className={styles.projectBar}>
                <div className={styles.projectBarText}>
                  <strong>{current.name}</strong>
                  <span className={styles.projectPath}>{current.path}</span>
                </div>
                {status?.policy?.models.length ? (
                  <Tooltip title={t("mindpool.projectModel.hint")}>
                    <Select
                      size="small"
                      style={{ width: 180 }}
                      aria-label={t("mindpool.projectModel.label")}
                      value={current.model ?? ""}
                      onChange={(model: string) => void chooseModel(model)}
                      options={[
                        { value: "", label: t("mindpool.projectModel.default") },
                        ...status.policy.models.map((m) => ({ value: m, label: m })),
                      ]}
                    />
                  </Tooltip>
                ) : null}
                <ImportMinute projectId={current.project_id} onDone={() => void loadCurrent()} />
                <Tooltip title={t("mindpool.projects.rescan")}>
                  <Button size="small" icon={<RefreshCw size={14} />} onClick={() => void loadCurrent(true)} />
                </Tooltip>
                <Popconfirm
                  title={t("mindpool.projects.removeConfirm")}
                  onConfirm={() => void remove()}
                >
                  <Button size="small">{t("mindpool.projects.remove")}</Button>
                </Popconfirm>
              </div>

              {!current.folder_exists ? (
                <div className={styles.warn}>{t("mindpool.projects.folderMissing")}</div>
              ) : null}

              {ov ? (
                <div className={styles.box}>
                  <h3 className={styles.boxTitle}>{t("mindpool.projects.overviewTitle")}</h3>
                  <p className={styles.muted}>
                    {t("mindpool.projects.overviewCounts", {
                      files: ov.file_count,
                      dirs: ov.dir_count,
                      size: formatSize(ov.total_size),
                    })}
                    {ov.truncated ? ` · ${t("mindpool.projects.truncated")}` : ""}
                  </p>
                  <div className={styles.tags}>
                    {Object.entries(ov.kinds).map(([k, n]) => (
                      <Tag key={k}>
                        {k} {n}
                      </Tag>
                    ))}
                  </div>
                  {topDirs.length ? (
                    <p className={styles.line}>
                      <span className={styles.label}>{t("mindpool.projects.folders")}</span>
                      {topDirs.slice(0, 12).map((d) => d.path).join("、")}
                    </p>
                  ) : null}
                  {ov.key_files.length ? (
                    <p className={styles.line}>
                      <span className={styles.label}>{t("mindpool.projects.keyFiles")}</span>
                      {ov.key_files.join("、")}
                    </p>
                  ) : null}
                </div>
              ) : null}

              <div className={styles.box}>
                <Input.TextArea
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  autoSize={{ minRows: 3, maxRows: 8 }}
                  placeholder={t("mindpool.projects.askPlaceholder")}
                  onPressEnter={(e) => {
                    if (e.metaKey || e.ctrlKey) {
                      e.preventDefault();
                      void send();
                    }
                  }}
                />
                <div className={styles.sendRow}>
                  <span className={styles.muted}>
                    {online ? t("mindpool.projects.askHint") : t("mindpool.projects.offlineHint")}
                  </span>
                  <Button
                    type="primary"
                    icon={<Send size={14} />}
                    loading={sending}
                    disabled={!online || !draft.trim() || !current.folder_exists}
                    onClick={() => void send()}
                  >
                    {t("mindpool.projects.ask")}
                  </Button>
                </div>
              </div>

              <div className={styles.box}>
                <h3 className={styles.boxTitle}>{t("mindpool.projects.conversations")}</h3>
                {cards.length ? (
                  cards.map((c) => (
                    <button
                      type="button"
                      key={c.threadId}
                      className={styles.threadItem}
                      onClick={() =>
                        navigate(`/chat/${encodeURIComponent(c.agentId)}/${encodeURIComponent(c.threadId)}`)
                      }
                    >
                      <Tag color={c.status === "running" ? "blue" : c.status === "waiting" ? "orange" : "default"}>
                        {t(`mindpool.home.columns.${c.status}`)}
                      </Tag>
                      <span className={styles.turnTitle}>{c.title || t("mindpool.home.untitled")}</span>
                      <span className={styles.muted}>{dayjs(c.lastActive).format("MM-DD HH:mm")}</span>
                    </button>
                  ))
                ) : (
                  <p className={styles.muted}>{t("mindpool.projects.noConversations")}</p>
                )}
              </div>
            </>
          )}
        </main>

        {current ? (
          <RightPanel
            project={current}
            results={results}
            turns={turns}
            onChanged={() => void loadCurrent()}
          />
        ) : null}
      </div>
      <FolderPicker
        open={picking}
        busy={creating}
        onCancel={() => setPicking(false)}
        onPick={(path, name) => void create(path, name)}
      />
    </PageShell>
  );
}
