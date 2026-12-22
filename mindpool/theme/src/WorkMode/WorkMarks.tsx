/**
 * Work mode only (batch 17): a strip at the top of every page saying that this is
 * work mode, and the person's name and today's date written faintly across the
 * pages, so a screenshot shows whose work it is. Both are company settings; neither
 * takes clicks.
 */
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import dayjs from "dayjs";
import { workApi, type ClientStatus } from "../mindpool/api";
import { cachedRole } from "../mindpool/role";
import "../i18n";

const REFRESH_MS = 60_000;

/** A tile with the text written at an angle, as a CSS background. */
export function watermarkTile(text: string, dark: boolean): string {
  const canvas = document.createElement("canvas");
  canvas.width = 320;
  canvas.height = 200;
  const ctx = canvas.getContext("2d");
  if (!ctx) return "";
  ctx.translate(160, 100);
  ctx.rotate((-20 * Math.PI) / 180);
  ctx.font = "14px sans-serif";
  ctx.textAlign = "center";
  ctx.fillStyle = dark ? "rgba(255,255,255,0.07)" : "rgba(0,0,0,0.06)";
  ctx.fillText(text, 0, 0);
  return canvas.toDataURL("image/png");
}

function Marks() {
  const { t } = useTranslation();
  const [status, setStatus] = useState<ClientStatus | null>(null);
  const [day, setDay] = useState(dayjs().format("YYYY-MM-DD"));

  useEffect(() => {
    let alive = true;
    const load = () => {
      workApi.status().then(
        (s) => alive && setStatus(s),
        () => undefined,
      );
      setDay(dayjs().format("YYYY-MM-DD"));
    };
    load();
    const timer = window.setInterval(load, REFRESH_MS);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  const policy = status?.policy;
  const who = status?.user?.label ?? "";
  const dark = typeof document !== "undefined" && document.documentElement.dataset.theme === "dark";
  const tile = useMemo(
    () => (policy?.watermark && who ? watermarkTile(`${who}  ${day}`, dark) : ""),
    [policy?.watermark, who, day, dark],
  );
  if (!policy) return null;
  const banner = policy.banner ? policy.banner_text || t("mindpool.marks.banner") : "";
  return (
    <>
      {banner ? (
        <div
          data-testid="mindpool-work-banner"
          style={{
            position: "fixed",
            top: 0,
            left: "50%",
            transform: "translateX(-50%)",
            zIndex: 1100,
            pointerEvents: "none",
            padding: "1px 12px",
            fontSize: 12,
            borderRadius: "0 0 6px 6px",
            background: "rgba(22, 104, 220, 0.85)",
            color: "#fff",
            whiteSpace: "nowrap",
          }}
        >
          {banner}
        </div>
      ) : null}
      {tile ? (
        <div
          data-testid="mindpool-watermark"
          aria-hidden
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 1090,
            pointerEvents: "none",
            backgroundImage: `url(${tile})`,
            backgroundRepeat: "repeat",
          }}
        />
      ) : null}
    </>
  );
}

export default function WorkMarks() {
  return cachedRole() === "work" ? <Marks /> : null;
}
