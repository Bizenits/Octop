/** Company server admin: desktop client versions the company publishes itself. */
import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  App,
  Button,
  Form,
  Input,
  Modal,
  Popconfirm,
  Progress,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from "antd";
import dayjs from "dayjs";
import {
  serverApi,
  type Release,
  type ReleaseList,
  type ReleasePlatform,
} from "../mindpool/api";
import "../i18n";

const PLATFORMS: ReleasePlatform[] = ["win_x64", "mac_arm", "mac_intel", "linux_x64", "win_arm"];

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function size(n?: number): string {
  if (!n) return "";
  return n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(0)} MB` : `${Math.ceil(n / 1024)} KB`;
}

function AssetCell({
  rel,
  platform,
  onChange,
}: {
  rel: Release;
  platform: ReleasePlatform;
  onChange: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const input = useRef<HTMLInputElement>(null);
  const [percent, setPercent] = useState<number | null>(null);
  const [linking, setLinking] = useState(false);
  const [form] = Form.useForm();
  const asset = rel.assets[platform];

  const upload = async (file: File) => {
    setPercent(0);
    try {
      await serverApi.uploadAsset(rel.version, platform, file, (p) => setPercent(Math.round(p)));
      await onChange();
    } catch (err) {
      message.error(errorText(err));
    } finally {
      setPercent(null);
    }
  };

  const link = async () => {
    const v = await form.validateFields();
    try {
      await serverApi.linkAsset(rel.version, platform, v.url.trim(), v.sha256.trim());
      setLinking(false);
      await onChange();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  if (percent !== null) return <Progress percent={percent} size="small" style={{ width: 120 }} />;
  return (
    <>
      {asset ? (
        <Space size={4} wrap>
          <Typography.Text title={asset.sha256}>
            {asset.name} {size(asset.size)}
          </Typography.Text>
          {asset.url ? <Tag>{t("mindpool.releases.external")}</Tag> : null}
          <Popconfirm
            title={t("mindpool.releases.removeAsset")}
            onConfirm={async () => {
              await serverApi.removeAsset(rel.version, platform).catch((e) => message.error(errorText(e)));
              await onChange();
            }}
          >
            <Button size="small" type="link" danger>
              {t("mindpool.releases.remove")}
            </Button>
          </Popconfirm>
        </Space>
      ) : (
        <Space size={4}>
          <Button size="small" onClick={() => input.current?.click()}>
            {t("mindpool.releases.upload")}
          </Button>
          <Button size="small" type="link" onClick={() => setLinking(true)}>
            {t("mindpool.releases.link")}
          </Button>
        </Space>
      )}
      <input
        ref={input}
        type="file"
        hidden
        accept=".exe,.msi,.dmg,.pkg,.deb,.AppImage"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) void upload(f);
        }}
      />
      <Modal
        open={linking}
        title={t("mindpool.releases.linkTitle")}
        onCancel={() => setLinking(false)}
        onOk={() => void link()}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="url" label={t("mindpool.releases.url")} rules={[{ required: true, pattern: /^https:\/\//, message: t("mindpool.releases.urlRule") }]}>
            <Input placeholder="https://" />
          </Form.Item>
          <Form.Item name="sha256" label="SHA-256" extra={t("mindpool.releases.shaHint")} rules={[{ required: true, pattern: /^[0-9a-fA-F]{64}$/, message: t("mindpool.releases.shaRule") }]}>
            <Input style={{ fontFamily: "monospace" }} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

export default function ReleasesTab() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const [data, setData] = useState<ReleaseList | null>(null);
  const [creating, setCreating] = useState(false);
  const [form] = Form.useForm();

  const load = useCallback(async () => {
    try {
      setData(await serverApi.releases());
    } catch (err) {
      message.error(errorText(err));
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const create = async () => {
    const v = await form.validateFields();
    try {
      await serverApi.createRelease(v.version.trim(), v.notes ?? "", !!v.required);
      setCreating(false);
      form.resetFields();
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  const patch = async (rel: Release, p: Partial<Release>) => {
    try {
      await serverApi.patchRelease(rel.version, p);
      await load();
    } catch (err) {
      message.error(errorText(err));
    }
  };

  return (
    <>
      <Typography.Paragraph type="secondary">{t("mindpool.releases.explain")}</Typography.Paragraph>
      <Space style={{ marginBottom: 12 }} wrap>
        <Button type="primary" onClick={() => setCreating(true)}>
          {t("mindpool.releases.new")}
        </Button>
        <Typography.Text>
          {t("mindpool.releases.latest")}：{data?.latest?.tag ?? "—"}
        </Typography.Text>
        <Typography.Text>
          {t("mindpool.releases.minimum")}：{data?.min_version || t("mindpool.releases.none")}
        </Typography.Text>
      </Space>
      <Table<Release>
        rowKey="version"
        size="small"
        dataSource={data?.releases ?? []}
        pagination={false}
        expandable={{
          expandedRowRender: (rel) => (
            <Table
              size="small"
              rowKey="p"
              pagination={false}
              dataSource={PLATFORMS.map((p) => ({ p }))}
              columns={[
                {
                  title: t("mindpool.releases.platform"),
                  dataIndex: "p",
                  width: 180,
                  render: (p: ReleasePlatform) => t(`mindpool.releases.platforms.${p}`),
                },
                {
                  title: t("mindpool.releases.installer"),
                  key: "a",
                  render: (_: unknown, row: { p: ReleasePlatform }) => (
                    <AssetCell rel={rel} platform={row.p} onChange={load} />
                  ),
                },
              ]}
            />
          ),
        }}
        columns={[
          { title: t("mindpool.releases.version"), dataIndex: "version", width: 120 },
          {
            title: t("mindpool.releases.state"),
            key: "state",
            width: 180,
            render: (_: unknown, r: Release) => (
              <Space size={4}>
                {r.published ? (
                  <Tag color="green">{t("mindpool.releases.published")}</Tag>
                ) : (
                  <Tag>{t("mindpool.releases.draft")}</Tag>
                )}
                {r.required ? <Tag color="orange">{t("mindpool.releases.required")}</Tag> : null}
              </Space>
            ),
          },
          {
            title: t("mindpool.releases.installers"),
            key: "n",
            width: 90,
            render: (_: unknown, r: Release) => Object.keys(r.assets).length,
          },
          { title: t("mindpool.releases.notes"), dataIndex: "notes", ellipsis: true },
          {
            title: t("mindpool.records.time"),
            dataIndex: "created_at",
            width: 140,
            render: (v: number) => dayjs.unix(v).format("YYYY-MM-DD HH:mm"),
          },
          {
            title: "",
            key: "act",
            width: 260,
            render: (_: unknown, r: Release) => (
              <Space size={4}>
                <Popconfirm
                  title={r.published ? t("mindpool.releases.unpublishConfirm") : t("mindpool.releases.publishConfirm")}
                  onConfirm={() => void patch(r, { published: !r.published })}
                >
                  <Button size="small" type={r.published ? "default" : "primary"} disabled={!Object.keys(r.assets).length}>
                    {r.published ? t("mindpool.releases.unpublish") : t("mindpool.releases.publish")}
                  </Button>
                </Popconfirm>
                <Switch
                  size="small"
                  checked={r.required}
                  onChange={(v) => void patch(r, { required: v })}
                  checkedChildren={t("mindpool.releases.requiredShort")}
                  unCheckedChildren={t("mindpool.releases.optionalShort")}
                />
                <Popconfirm
                  title={t("mindpool.releases.deleteConfirm")}
                  onConfirm={async () => {
                    await serverApi.deleteRelease(r.version).catch((e) => message.error(errorText(e)));
                    await load();
                  }}
                >
                  <Button size="small" danger type="link">
                    {t("mindpool.releases.delete")}
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        open={creating}
        title={t("mindpool.releases.new")}
        onCancel={() => setCreating(false)}
        onOk={() => void create()}
      >
        <Form form={form} layout="vertical" initialValues={{ required: false }}>
          <Form.Item
            name="version"
            label={t("mindpool.releases.version")}
            extra={t("mindpool.releases.versionHint")}
            rules={[{ required: true, pattern: /^v?\d+\.\d+\.\d+([.-]?[A-Za-z0-9]+)*$/, message: t("mindpool.releases.versionRule") }]}
          >
            <Input placeholder="1.1.0" />
          </Form.Item>
          <Form.Item name="notes" label={t("mindpool.releases.notes")}>
            <Input.TextArea rows={3} />
          </Form.Item>
          <Form.Item name="required" label={t("mindpool.releases.requiredLabel")} valuePropName="checked" extra={t("mindpool.releases.requiredHint")}>
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
