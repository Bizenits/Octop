/**
 * On pages outside the main layout (login, first-run setup) the sidebar
 * toggle is not there, so the desktop client shows this small switch instead.
 */
import { useEffect, useState } from "react";
import { Button } from "antd";
import { useTranslation } from "react-i18next";
import "../i18n";
import { fetchRole, type MindpoolRole } from "../mindpool/role";
import { canSwitchMode, switchMode } from "./mode";

export default function FloatingModeSwitch() {
  const { t } = useTranslation();
  // These pages load before the role is cached, so ask the server.
  const [role, setRole] = useState<MindpoolRole | undefined>(undefined);
  useEffect(() => {
    void fetchRole().then(setRole);
  }, []);
  if (role === undefined || role === "server" || !canSwitchMode()) return null;
  const target = role === "work" ? "personal" : "work";
  return (
    <div style={{ position: "fixed", left: 16, bottom: 16, zIndex: 1000 }}>
      <Button size="small" onClick={() => switchMode(target)} data-testid="mindpool-mode-floating">
        {t("mindpool.mode.switchTo", { mode: t(`mindpool.mode.${target}`) })}
      </Button>
    </div>
  );
}
