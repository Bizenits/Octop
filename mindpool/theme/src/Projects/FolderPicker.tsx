/** Pick a folder on this computer: type a path or browse with upstream's dir listing. */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, Empty, Input, List, Modal } from "antd";
import { ArrowUp, Folder } from "lucide-react";
import { workApi } from "../mindpool/api";
import "../i18n";
import styles from "./projects.module.less";

export function parentDir(path: string): string {
  const clean = path.replace(/[\\/]+$/, "");
  const idx = Math.max(clean.lastIndexOf("/"), clean.lastIndexOf("\\"));
  if (idx <= 0) return clean.includes("\\") ? clean.slice(0, 3) : "/";
  const parent = clean.slice(0, idx);
  return /^[A-Za-z]:$/.test(parent) ? `${parent}\\` : parent;
}

export default function FolderPicker({
  open,
  busy,
  onCancel,
  onPick,
}: {
  open: boolean;
  busy: boolean;
  onCancel: () => void;
  onPick: (path: string, name: string) => void;
}) {
  const { t } = useTranslation();
  const [path, setPath] = useState("");
  const [name, setName] = useState("");
  const [entries, setEntries] = useState<{ path: string; name: string }[]>([]);
  const [error, setError] = useState<string | null>(null);

  const browse = useCallback(async (target: string) => {
    try {
      const res = await workApi.dirs(target);
      setPath(res.path);
      setEntries(res.entries);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    setName("");
    void workApi
      .roots()
      .then((r) => browse(r.roots[0] ?? "/"))
      .catch(() => browse("/"));
  }, [open, browse]);

  return (
    <Modal
      open={open}
      title={t("mindpool.projects.pickTitle")}
      onCancel={onCancel}
      okText={t("mindpool.projects.pickOk")}
      okButtonProps={{ disabled: !path.trim(), loading: busy }}
      onOk={() => onPick(path.trim(), name.trim())}
      width={640}
      destroyOnClose
    >
      <p className={styles.muted}>{t("mindpool.projects.pickHint")}</p>
      <div className={styles.pickRow}>
        <Button
          icon={<ArrowUp size={14} />}
          onClick={() => void browse(parentDir(path))}
          aria-label={t("mindpool.projects.up")}
        />
        <Input
          value={path}
          onChange={(e) => setPath(e.target.value)}
          onPressEnter={() => void browse(path)}
          placeholder="/Users/me/Documents/项目A"
        />
        <Button onClick={() => void browse(path)}>{t("mindpool.projects.go")}</Button>
      </div>
      {error ? <p className={styles.error}>{error}</p> : null}
      <div className={styles.pickList}>
        {entries.length ? (
          <List
            size="small"
            dataSource={entries}
            renderItem={(e) => (
              <List.Item className={styles.pickItem} onClick={() => void browse(e.path)}>
                <Folder size={14} /> <span>{e.name}</span>
              </List.Item>
            )}
          />
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("mindpool.projects.noSubdirs")} />
        )}
      </div>
      <Input
        style={{ marginTop: 12 }}
        value={name}
        onChange={(e) => setName(e.target.value)}
        placeholder={t("mindpool.projects.namePlaceholder")}
        maxLength={80}
      />
    </Modal>
  );
}
