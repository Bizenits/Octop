/** On the employee's computer: tell them when the company's check replaced or flagged something. */
import { useEffect } from "react";
import { useTranslation } from "react-i18next";
import { App } from "antd";
import { cachedRole } from "../mindpool/role";
import { complianceApi } from "./api";
import "../i18n";

const EVERY = 5000;
const SEEN = "mindpool:dlp-seen";

function Watch() {
  const { t } = useTranslation();
  const { notification } = App.useApp();
  useEffect(() => {
    let stopped = false;
    const look = async () => {
      if (document.hidden) return;
      try {
        const seen = Number(window.localStorage.getItem(SEEN) ?? 0);
        const { last, items } = await complianceApi.notices(seen);
        if (stopped) return;
        window.localStorage.setItem(SEEN, String(last));
        for (const level of ["mask", "remind"] as const) {
          const rules = Array.from(new Set(items.filter((i) => i.level === level).map((i) => i.rule)));
          if (rules.length)
            notification.warning({
              message: t(`mindpool.compliance.notice.${level}`),
              description: t(`mindpool.compliance.notice.${level}Text`, { rules: rules.join("、") }),
              duration: 10,
            });
        }
      } catch {
        // The next look tries again.
      }
    };
    void look();
    const timer = window.setInterval(() => void look(), EVERY);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [notification, t]);
  return null;
}

export default function DlpNotice() {
  const role = cachedRole();
  return role === "work" || role === "personal" ? <Watch /> : null;
}
