/** Right column of a project: results, changes, and per-turn undo. */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Button, Checkbox, Empty, List, Modal, Tabs, Tag, Tooltip } from "antd";
import { ExternalLink, FileText, FolderOpen, Undo2 } from "lucide-react";
import dayjs from "dayjs";
import {
  workApi,
  type FileOp,
  type Project,
  type ResultFile,
  type RewindResult,
  type Turn,
} from "../mindpool/api";
import { OfficeRemoveButton, SchedulePanel, SearchPanel, TimelinePanel } from "./WorkTools";
import ArchiveButton from "../Collab/ArchiveButton";
import "../i18n";
import styles from "./projects.module.less";

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

const OP_COLOR: Record<FileOp, string> = { added: "green", modified: "blue", deleted: "red" };

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function RightPanel({
  project,
  results,
  turns,
  onChanged,
}: {
  project: Project;
  results: ResultFile[];
  turns: Turn[];
  onChanged: () => void;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [diff, setDiff] = useState<{ title: string; text: string } | null>(null);
  const [rewind, setRewind] = useState<{ turn: Turn; preview: RewindResult } | null>(null);
  const [overwrite, setOverwrite] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);

  const open = async (path: string, reveal: boolean) => {
    try {
      await workApi.open(project.project_id, path, reveal);
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const showDiff = async (turn: Turn, file: Turn["files"][number]) => {
    try {
      const res = await workApi.diff(project.agent_id, turn, file.path);
      setDiff({ title: file.rel, text: res.diff || t("mindpool.projects.noDiff") });
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const startRewind = async (turn: Turn) => {
    try {
      const preview = await workApi.rewind(project.project_id, turn, false);
      setOverwrite([]);
      setRewind({ turn, preview });
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const applyRewind = async () => {
    if (!rewind) return;
    setBusy(true);
    try {
      const res = await workApi.rewind(project.project_id, rewind.turn, true, overwrite);
      message.success(t("mindpool.projects.undone", { count: res.applied.length }));
      setRewind(null);
      onChanged();
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const blocked = rewind
    ? rewind.preview.changed_outside.some((f) => !overwrite.includes(f.path))
    : false;

  const resultsTab = results.length ? (
    <>
    <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 8 }}>
      <ArchiveButton
        projectId={project.project_id}
        projectName={project.name}
        paths={picked.filter((p) => results.some((r) => r.path === p))}
        onDone={() => setPicked([])}
      />
    </div>
    <List
      size="small"
      dataSource={results}
      renderItem={(r) => (
        <List.Item
          actions={[
            <Tooltip key="o" title={t("mindpool.projects.open")}>
              <Button size="small" icon={<ExternalLink size={14} />} onClick={() => void open(r.path, false)} />
            </Tooltip>,
            <Tooltip key="r" title={t("mindpool.projects.reveal")}>
              <Button size="small" icon={<FolderOpen size={14} />} onClick={() => void open(r.path, true)} />
            </Tooltip>,
            ...(r.op === "office"
              ? [<OfficeRemoveButton key="d" project={project} path={r.path} onDone={onChanged} />]
              : []),
          ]}
        >
          <List.Item.Meta
            avatar={
              <Checkbox
                checked={picked.includes(r.path)}
                onChange={(e) =>
                  setPicked((p) => (e.target.checked ? [...p, r.path] : p.filter((x) => x !== r.path)))
                }
              >
                <FileText size={16} />
              </Checkbox>
            }
            title={
              <>
                {r.name} {r.op === "office" ? <Tag color="purple">{t("mindpool.projectTools.officeTag")}</Tag> : null}
              </>
            }
            description={
              <span className={styles.muted}>
                {r.path} · {formatSize(r.size)} · {dayjs.unix(r.mtime).format("MM-DD HH:mm")}
                <br />
                {t("mindpool.projects.fromTurn", { title: r.thread_title || t("mindpool.home.untitled") })}
              </span>
            }
          />
        </List.Item>
      )}
    />
    </>
  ) : (
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("mindpool.projects.noResults")} />
  );

  const changesTab = turns.length ? (
    <List
      size="small"
      dataSource={turns}
      renderItem={(turn) => (
        <List.Item>
          <div className={styles.turn}>
            <div className={styles.turnHead}>
              <span>{dayjs.unix(turn.at).format("MM-DD HH:mm")}</span>
              <span className={styles.turnTitle}>{turn.title || t("mindpool.home.untitled")}</span>
              {turn.reverted ? <Tag>{t("mindpool.projects.reverted")}</Tag> : null}
            </div>
            {turn.files.map((f) => (
              <button
                type="button"
                key={f.path}
                className={styles.fileLink}
                onClick={() => void showDiff(turn, f)}
              >
                <Tag color={OP_COLOR[f.op]}>{t(`mindpool.projects.op.${f.op}`)}</Tag>
                {f.rel}
              </button>
            ))}
          </div>
        </List.Item>
      )}
    />
  ) : (
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("mindpool.projects.noChanges")} />
  );

  const checkpointsTab = turns.length ? (
    <List
      size="small"
      dataSource={turns}
      renderItem={(turn) => (
        <List.Item
          actions={[
            <Button
              key="u"
              size="small"
              icon={<Undo2 size={14} />}
              disabled={turn.reverted}
              onClick={() => void startRewind(turn)}
            >
              {turn.reverted ? t("mindpool.projects.reverted") : t("mindpool.projects.undoTurn")}
            </Button>,
          ]}
        >
          <List.Item.Meta
            title={turn.title || t("mindpool.home.untitled")}
            description={
              <span className={styles.muted}>
                {dayjs.unix(turn.at).format("MM-DD HH:mm")} ·{" "}
                {t("mindpool.projects.filesChanged", { count: turn.files.length })}
              </span>
            }
          />
        </List.Item>
      )}
    />
  ) : (
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("mindpool.projects.noCheckpoints")} />
  );

  return (
    <div className={styles.panel}>
      <Tabs
        size="small"
        destroyInactiveTabPane
        items={[
          { key: "results", label: t("mindpool.projects.tabs.results"), children: resultsTab },
          { key: "changes", label: t("mindpool.projects.tabs.changes"), children: changesTab },
          { key: "checkpoints", label: t("mindpool.projects.tabs.checkpoints"), children: checkpointsTab },
          { key: "timeline", label: t("mindpool.projectTools.tabs.timeline"), children: <TimelinePanel project={project} /> },
          {
            key: "search",
            label: t("mindpool.projectTools.tabs.search"),
            children: <SearchPanel project={project} onOpen={(p) => void open(p, false)} />,
          },
          { key: "schedule", label: t("mindpool.projectTools.tabs.schedule"), children: <SchedulePanel project={project} /> },
        ]}
      />
      <Modal
        open={!!diff}
        title={diff?.title}
        footer={null}
        width={760}
        onCancel={() => setDiff(null)}
      >
        <pre className={styles.diff}>{diff?.text}</pre>
      </Modal>
      <Modal
        open={!!rewind}
        title={t("mindpool.projects.undoTitle")}
        okText={t("mindpool.projects.undoOk")}
        okButtonProps={{ disabled: blocked || !rewind?.preview.can_apply && !overwrite.length, loading: busy }}
        onOk={() => void applyRewind()}
        onCancel={() => setRewind(null)}
      >
        {rewind ? (
          <>
            {rewind.preview.safe.length ? (
              <>
                <p>{t("mindpool.projects.undoSafe")}</p>
                <ul>
                  {rewind.preview.safe.map((f) => (
                    <li key={f.path}>
                      <Tag color={OP_COLOR[f.op]}>{t(`mindpool.projects.undoOp.${f.op}`)}</Tag>
                      {f.path}
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
            {rewind.preview.changed_outside.length ? (
              <>
                <p>{t("mindpool.projects.undoOutside")}</p>
                {rewind.preview.changed_outside.map((f) => (
                  <div key={f.path}>
                    <Checkbox
                      checked={overwrite.includes(f.path)}
                      onChange={(e) =>
                        setOverwrite((cur) =>
                          e.target.checked ? [...cur, f.path] : cur.filter((x) => x !== f.path),
                        )
                      }
                    >
                      {t("mindpool.projects.overwrite", { path: f.path })}
                    </Checkbox>
                  </div>
                ))}
              </>
            ) : null}
          </>
        ) : null}
      </Modal>
    </div>
  );
}
