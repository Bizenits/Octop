/** Company server admin: from where employees can search company knowledge. */
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { App, Form, Spin, Switch, Typography } from "antd";
import { serverApi, type KnowledgeAccess } from "../mindpool/api";
import "../i18n";

export default function KnowledgeAccessPanel() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [view, setView] = useState<KnowledgeAccess | null>(null);

  useEffect(() => {
    serverApi
      .knowledgeAccess()
      .then(setView)
      .catch((err: unknown) => message.error(err instanceof Error ? err.message : String(err)));
  }, [message]);

  if (!view) return <Spin />;
  const save = async (patch: Partial<KnowledgeAccess["settings"]>) => {
    try {
      setView(await serverApi.saveKnowledgeAccess({ ...view.settings, ...patch }));
      message.success(t("mindpool.knowledge.saved"));
    } catch (err) {
      message.error(err instanceof Error ? err.message : String(err));
    }
  };
  return (
    <>
      <Form layout="vertical" style={{ maxWidth: 720 }}>
        <Typography.Paragraph type="secondary">{t("mindpool.knowledge.explain")}</Typography.Paragraph>
        <Form.Item label={t("mindpool.knowledge.workTools")} extra={t("mindpool.knowledge.workToolsHint")}>
          <Switch checked={view.settings.work_tools} onChange={(work_tools) => void save({ work_tools })} />
        </Form.Item>
        <Form.Item label={t("mindpool.semantic.label")} extra={t("mindpool.semantic.hint")}>
          <Switch checked={view.settings.semantic ?? true} onChange={(semantic) => void save({ semantic })} />
          {view.semantic ? (
            <Typography.Text type="secondary" style={{ marginLeft: 12 }}>
              {view.semantic.ready
                ? t("mindpool.semantic.ready", { indexed: view.semantic.indexed, items: view.semantic.items })
                : t("mindpool.semantic.notReady")}
            </Typography.Text>
          ) : null}
        </Form.Item>
        <Form.Item label={t("mindpool.knowledge.mcp")} extra={t("mindpool.knowledge.mcpHint")}>
          <Switch checked={view.settings.mcp} onChange={(mcp) => void save({ mcp })} />
        </Form.Item>
        {view.settings.mcp ? (
          <Form.Item label={t("mindpool.knowledge.address")}>
            <Typography.Text code copyable>
              {view.mcp_url}
            </Typography.Text>
          </Form.Item>
        ) : null}
      </Form>
    </>
  );
}
