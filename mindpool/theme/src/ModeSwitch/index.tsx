/** Pick personal or work mode (desktop client). */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, Button, Tag } from "antd";
import PageShell from "@/layouts/PageShell";
import "../i18n";
import styles from "../WorkMode/work.module.less";
import { canSwitchMode, currentMode, switchMode, type Mode } from "./mode";

const MODES: Mode[] = ["personal", "work"];

export default function ModeSwitchPage() {
  const { t } = useTranslation();
  const now = currentMode();
  const can = canSwitchMode();
  const [switching, setSwitching] = useState(false);

  return (
    <PageShell title={t("mindpool.mode.title")} subtitle={t("mindpool.mode.subtitle")}>
      {can ? null : (
        <Alert type="info" showIcon message={t("mindpool.mode.desktopOnly")} style={{ maxWidth: 720, marginBottom: 16 }} />
      )}
      {MODES.map((m) => (
        <div key={m} className={styles.card} data-mode={m}>
          <h3 className={styles.title}>
            {t(`mindpool.mode.${m}`)}{" "}
            {m === now ? <Tag color="blue">{t("mindpool.mode.current")}</Tag> : null}
          </h3>
          <p className={styles.muted}>{t(`mindpool.mode.${m}Hint`)}</p>
          {m !== now && can ? (
            <Button
              type="primary"
              loading={switching}
              onClick={() => {
                setSwitching(true);
                switchMode(m);
              }}
            >
              {t("mindpool.mode.switchTo", { mode: t(`mindpool.mode.${m}`) })}
            </Button>
          ) : null}
        </div>
      ))}
      {switching ? <p className={styles.muted} style={{ marginTop: 12 }}>{t("mindpool.mode.switching")}</p> : null}
    </PageShell>
  );
}
