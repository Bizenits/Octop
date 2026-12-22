/**
 * Overlay of dashboard/src/pages/Setup/index.tsx.
 *
 * In the desktop client's work mode there is nothing for the employee to set
 * up: the local database is the default file, the local account is the
 * desktop's built-in "local" account, and models come from the company. So
 * the wizard runs by itself and lands on the work-mode page, where the next
 * step is signing in with the company account. Everywhere else the upstream
 * wizard is unchanged.
 */
import { useEffect, useState } from "react";
import { Button, Result, Spin } from "antd";
import { useTranslation } from "react-i18next";
import UpstreamSetup from "../../../dashboard/src/pages/Setup/index.tsx";
import { wizardApi, wizardSession } from "../../../dashboard/src/pages/Setup/wizardClient";
import { authApi } from "../../../dashboard/src/api/modules/auth";
import { setAuthToken } from "../../../dashboard/src/api/request";
import { preferencesApi } from "../../../dashboard/src/api/modules/preferences";
import { isDesktopShell } from "../../../dashboard/src/utils/desktopBridge";
import { fetchRole, type MindpoolRole } from "../src/mindpool/role";
import "../src/i18n";
import FloatingModeSwitch from "../src/ModeSwitch/FloatingModeSwitch";

const LOCAL_USERNAME = "local";

export async function autoSetupWorkMode(): Promise<string> {
  const status = await authApi.getAuthStatus();
  if (!status.setup_required) return "/";
  if (status.wizard_password_required) throw new Error("wizard password required");
  const { wizard_token } = await wizardApi.begin();
  wizardSession.saveToken(wizard_token);
  if (!status.database_bound) await wizardApi.applyDatabase({ driver: "sqlite", sqlite_path: "octop.db" });
  const locale = navigator.language?.toLowerCase().startsWith("zh") ? "zh" : "en";
  const admin = await wizardApi.createAdmin({ username: LOCAL_USERNAME, display_name: LOCAL_USERNAME, locale }, wizard_token);
  await wizardApi.finish({ provider_draft: null }, wizard_token);
  wizardSession.clearAll();
  setAuthToken(admin.access_token, true);
  // The upstream welcome tour points at model and channel settings, which the
  // company manages in work mode.
  await preferencesApi.patch({ onboarding_completed: true }).catch(() => undefined);
  return "/mindpool/work";
}

function WorkAutoSetup() {
  const { t } = useTranslation();
  const [error, setError] = useState<string | null>(null);
  const [manual, setManual] = useState(false);

  useEffect(() => {
    let cancelled = false;
    autoSetupWorkMode()
      .then((next) => {
        if (!cancelled) window.location.replace(next);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (manual) return <UpstreamSetup />;
  if (error) {
    return (
      <Result
        status="warning"
        title={t("mindpool.setup.failed")}
        subTitle={error}
        extra={<Button onClick={() => setManual(true)}>{t("mindpool.setup.manual")}</Button>}
      />
    );
  }
  return (
    <div style={{ display: "flex", minHeight: "80vh", alignItems: "center", justifyContent: "center" }}>
      <Spin tip={t("mindpool.setup.preparing")} size="large">
        <div style={{ width: 240, height: 80 }} />
      </Spin>
    </div>
  );
}

export default function Setup() {
  const desktop = isDesktopShell();
  // The role is normally cached by the main layout, which setup never loads.
  const [role, setRole] = useState<MindpoolRole | undefined>(desktop ? undefined : null);
  useEffect(() => {
    if (!desktop) return;
    void fetchRole().then(setRole);
  }, [desktop]);
  if (role === undefined) return <Spin fullscreen />;
  if (desktop && role === "work") return <WorkAutoSetup />;
  return (
    <>
      <UpstreamSetup />
      <FloatingModeSwitch />
    </>
  );
}
