/**
 * Personal ⇄ work switch shown at the top of the sidebar in the desktop client.
 * One click (and a confirm, since the client restarts) changes the mode.
 */
import type { MouseEvent } from "react";
import { App, Switch } from "antd";
import { useTranslation } from "react-i18next";
import "../i18n";
import { currentMode, switchMode, type Mode } from "./mode";

export default function ModeToggle() {
  const { t } = useTranslation();
  const { modal } = App.useApp();
  const now = currentMode();
  const target: Mode = now === "work" ? "personal" : "work";

  const ask = (e: MouseEvent) => {
    // The toggle sits inside a sidebar link; switching is its own action.
    e.preventDefault();
    e.stopPropagation();
    modal.confirm({
      title: t("mindpool.mode.confirmTitle", { mode: t(`mindpool.mode.${target}`) }),
      content: t("mindpool.mode.confirmBody"),
      okText: t("mindpool.mode.switchTo", { mode: t(`mindpool.mode.${target}`) }),
      onOk: () => switchMode(target),
    });
  };

  return (
    <span onClick={ask} style={{ display: "inline-flex" }} data-testid="mindpool-mode-toggle">
      <Switch
        size="small"
        checked={now === "work"}
        checkedChildren={t("mindpool.mode.short.work")}
        unCheckedChildren={t("mindpool.mode.short.personal")}
        aria-label={t("mindpool.mode.switchTo", { mode: t(`mindpool.mode.${target}`) })}
      />
    </span>
  );
}
