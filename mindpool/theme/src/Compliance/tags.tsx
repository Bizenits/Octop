import { useTranslation } from "react-i18next";
import { Tag } from "antd";
import type { DlpLevel, DlpStatus } from "./api";

export function LevelTag({ level }: { level: DlpLevel }) {
  const { t } = useTranslation();
  const color = { block: "red", mask: "orange", remind: "blue" }[level];
  return <Tag color={color}>{t(`mindpool.compliance.level.${level}`)}</Tag>;
}

export function StatusTag({ status }: { status: DlpStatus }) {
  const { t } = useTranslation();
  const color = { open: undefined, appealed: "gold", allowed: "green", upheld: undefined }[status];
  return <Tag color={color}>{t(`mindpool.compliance.status.${status}`)}</Tag>;
}
