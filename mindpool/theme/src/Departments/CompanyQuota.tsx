/** Company server admin: the whole company's monthly token total. */
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, InputNumber, Space, Typography } from "antd";
import type { DepartmentsView } from "../mindpool/api";
import "../i18n";

export default function CompanyQuota({
  value,
  onSave,
}: {
  value: DepartmentsView["company"];
  onSave: (monthly_token_quota: number) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [quota, setQuota] = useState(value.monthly_token_quota);
  useEffect(() => setQuota(value.monthly_token_quota), [value.monthly_token_quota]);
  const used = value.used_this_month.toLocaleString();
  return (
    <div style={{ marginBottom: 20 }}>
      <Space wrap>
        {t("mindpool.dept.companyQuota")}
        <InputNumber
          min={0}
          step={1000000}
          style={{ width: 180 }}
          aria-label={t("mindpool.dept.companyQuota")}
          value={quota}
          onChange={(v) => setQuota(v ?? 0)}
        />
        <Button disabled={quota === value.monthly_token_quota} onClick={() => void onSave(quota)}>
          {t("mindpool.dept.save")}
        </Button>
        <Typography.Text>
          {t("mindpool.dept.companyUsed", { used })}
          {value.monthly_token_quota
            ? ` / ${value.monthly_token_quota.toLocaleString()}（${Math.floor((value.used_this_month * 100) / value.monthly_token_quota)}%）`
            : ""}
        </Typography.Text>
      </Space>
      <br />
      <Typography.Text type="secondary">{t("mindpool.dept.companyQuotaHint")}</Typography.Text>
    </div>
  );
}
