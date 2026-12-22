# Mindpool 多人协同开发规范

本文写给参与 Mindpool 开发的人（公司内部开发者、外部贡献者、AI 编码助手会话），规定分工、分支、提交、评审、测试、发布和文档的做法。开发环境、代码结构和测试命令见 [manual/09-开发者指南](manual/09-开发者指南.md)，跟进上游见 [manual/10-跟进上游版本](manual/10-跟进上游版本.md)。

## 1. 基本规则

1. **不改上游代码。** 只改 `mindpool/`、`.github/workflows/mindpool-*.yml` 和 `.github/CODEOWNERS`；升级有安全公告的依赖时可以改 `uv.lock`、`dashboard/package-lock.json`，并在合并请求里说明（合并上游时要重做，见跟进上游文档）。确需改上游，先给上游提问题或合并请求；临时绕开写在扩展里并登记在 README“绕开的上游问题”。
2. **主线只进经过评审的合并请求。** 任何人（含维护者和 AI 会话）都不直接推 `mindpool/main` 和 `mindpool/release`。目前只有一个开发会话在做，仍是直接推送；第二位开发者加入前，由仓库管理员按第 5 节打开分支保护，从那时起执行。
3. **公开与私有分开。** 公开仓库不放公司信息、客户信息、密钥、内部地址；产品设计文档只放私有仓库 `Bizenits/mindpool`。
4. **每个改动都能单独试用和回退。** 一个合并请求只做一件事，带测试和文档。

## 2. 角色

| 角色 | 职责 | 权限 |
| --- | --- | --- |
| 产品负责人 | 定优先级、批准设计、验收每批 | 私有库读写；公开仓库管理员 |
| 维护者 | 评审合并、发版、跟进上游、维护 CI | 公开仓库写；私有库读写 |
| 模块负责人 | 对所负责目录的改动做必需评审（见第 4 节） | 公开仓库写 |
| 贡献者 | 认领任务、提交合并请求 | 从自己的 fork 或功能分支提交；私有库按需授权只读 |
| AI 编码会话 | 和贡献者相同；一个会话只认领一个任务 | 同贡献者；不能合并自己的合并请求 |

## 3. 任务与认领

- 任务来源：`ROADMAP.md` 的批次拆成 GitHub Issue，每个 Issue 写清目标、验收标准、涉及目录。标签：`batch-8`、`area:ext-server`、`area:ext-client`、`area:theme`、`area:desktop`、`area:docs`、`upstream-sync`、`bug`、`security`。
- 认领：在 Issue 里留言认领并指派给自己；同一 Issue 同时只有一个人或一个 AI 会话在做。超过 3 个工作日没有进展的认领会被释放。
- 大功能先写设计：涉及新表、新接口、新策略字段或跨两个以上模块的功能，先在私有库 `mindpool/docs/` 写设计（或在 Issue 里写要点），产品负责人确认后再开工。
- 并行开发前先对齐接缝：两个任务都要改 `server/store.py`、`server/policy.py`、`theme/src/i18n.ts`、`theme/src/mindpool/api.ts` 这类共享文件时，在 Issue 里约定谁先合并，后者基于前者重做。

## 4. 目录负责制

| 目录 | 内容 | 必需评审 |
| --- | --- | --- |
| `mindpool/ext/src/mindpool_ext/server/` | 服务端：存储、策略、网关、记录、分析、目录、版本 | 服务端负责人 |
| `mindpool/ext/src/mindpool_ext/client/` | 员工电脑：入网、同步、中继、记录整理、项目 | 客户端负责人 |
| `mindpool/ext/src/mindpool_ext/records_shape.py`、脱敏规则、`server/dlp.py`、`server/access.py`、鉴权 | 安全相关 | 维护者 + 安全复核 |
| `mindpool/theme/` | 界面 | 界面负责人 |
| `mindpool/desktop/`、`.github/workflows/mindpool-*.yml` | 桌面端和打包 | 维护者 |
| `mindpool/brand/` | 品牌 | 产品负责人 |
| `mindpool/manual/`、`README.md`、`CHANGELOG.md`、`ROADMAP.md` | 文档 | 维护者 |

`.github/CODEOWNERS` 按上表自动请求评审。各负责人的账号还没定，先都写 `@Bizenits`；定了以后改对应那几行。GitHub 不会请合并请求的作者评审自己；要把“负责人批准”设为合并的条件，需在分支保护里打开。

## 5. 分支

| 分支 | 用途 | 规则 |
| --- | --- | --- |
| `main` | 上游 `main` 的镜像 | 只同步上游，不放 Mindpool 改动 |
| `mindpool/main` | Mindpool 开发主线 | 受保护：必须经合并请求、至少 1 人评审通过、检查通过；禁止强推 |
| `mindpool/release` | 发布 | 受保护：只有维护者能推；推送即打包发布 |
| `feat/<issue>-<简述>` | 功能 | 从 `mindpool/main` 拉出 |
| `fix/<issue>-<简述>` | 修复 | 同上 |
| `docs/<简述>` | 文档 | 同上 |
| `sync/upstream-<版本>` | 合并上游 | 见跟进上游文档 |

外部贡献者从自己的 fork 提交合并请求到 `mindpool/main`。分支合并后删除。

## 6. 提交与合并请求

**提交信息**（英文或中文均可，同一合并请求内保持一致）：

```
<type>(<scope>): <做了什么>

<为什么这么做、有什么取舍>
```

`type`：`feat`、`fix`、`docs`、`test`、`refactor`、`ci`、`chore`；`scope` 一般是 `mindpool`。AI 会话的提交加 `Co-Authored-By` 行，标明使用的模型和会话。

**合并请求说明**包含：

- 对应 Issue；改动前后用户看到的区别（“之前 / 之后”两段）。
- 涉及的接缝（数据库表、配置包字段、接口、上游模块），以及向后兼容说明：老客户端连新服务端、新客户端连老服务端是否都能工作。
- 怎么验证：跑了哪些测试，新增了哪些测试，界面改动附截图。
- 文档改了哪些（README、manual、CHANGELOG 的“未发布”）。

**合并方式**：用“压缩合并”（squash），主线一个合并请求一个提交；合并上游用普通合并，保留上游历史。

## 7. 评审要点

- 是否改了上游文件；是否把设计文档、公司信息或密钥放进了公开仓库。
- 数据库：新表进 `SCHEMA`、新列进 `MIGRATIONS`；SQL 兼容 SQLite 和外部数据库；不用方言和保留字。
- 兼容：配置包新增字段要有默认值，老客户端忽略未知字段不出错；接口只加不删，删除要先标记废弃一个版本。
- 安全：设备令牌、员工数据的访问是否鉴权；管理员查看员工数据是否留痕；上传前是否脱敏；网关业务拒绝不用 429 和 401/403。
- 隐私：新增上报内容是否写进员工确认的说明，并提高说明版本；新增和员工相关的表要加进“删除员工数据”的清单（`server/privacy.py` 的 `DELETED`）。
- 管理接口：新的管理路由要在 `server/access.py` 的 `ROUTES` 里登记属于哪类职责（系统、审计、业务），非 GET 的路由要在界面 `i18nCompany.ts` 的 `log` 里起中文名，新的设置字段要在 `fields` 里有名称；`test_admin_log.py` 和 `test_compliance.py` 会检查。
- 多台服务端：后台循环要先拿数据库租约（`rt.cluster.lead(名称, 有效期)`），同一时间只在一台上跑；计数和限频放数据库，不放进程内存。
- 界面：中英文文案都有；不出现上游产品名（构建时会被替换）。
- 测试：新功能有单测或端到端检查；修复有回归测试。

## 8. 持续集成

每个合并请求必须通过：

| 检查 | 命令 |
| --- | --- |
| Python 风格与类型 | `uv run ruff check mindpool/ext`、`uv run ruff format --check mindpool/ext`、`uv run mypy mindpool/ext/src` |
| Python 单测 | `uv run pytest -q mindpool/ext/tests` |
| 界面 | `bash mindpool/theme/scripts/build.sh`（tsc、vitest、构建、品牌检查） |
| 桌面端 | `cd mindpool/desktop && node --test --experimental-strip-types main/mode.test.ts main/update.test.ts` |
| 端到端（涉及后端流程时） | `mindpool/ext/tests/e2e/` 下相关脚本（顺序见开发者指南）；涉及存储或后台任务时，再用 `SERVER_DB=postgresql://… SECOND_SERVER=1` 在两台服务端上跑一遍 |
| 升级（涉及表结构或配置包时） | `mindpool/ext/tests/upgrade/drill.sh <上一个发布的代码目录>` |

除端到端外，都由 `.github/workflows/mindpool-ci.yml` 自动运行：指向 `mindpool/main` 的合并请求，以及推送到 `mindpool/main` 时（公开仓库的标准机器不占免费额度）。端到端仍要在本机跑，结果写进合并请求。另有 `.github/workflows/mindpool-audit.yml` 每周、以及锁文件变化时做依赖安全审计（Python 和网页依赖），暂时没有修复版本的公告登记在 `mindpool/security/audit-allowlist.txt` 并写明原因。待办（仓库管理员）：在分支保护里把 `Python (ruff, mypy, pytest)`、`Interface (tsc, vitest, build, brand)`、`Desktop (unit tests)` 设为必需检查。上游自带的 `ci.yml` 等工作流也会在 fork 上运行，可在仓库设置里只保留 Mindpool 需要的工作流。

## 9. 版本与发布

- 版本号在 `mindpool/VERSION`，语义：主版本（不兼容的协议或数据变化）、次版本（新批次或新功能）、修订（修复）。
- 每个合并请求在 `CHANGELOG.md` 的“未发布”下加一行；发版时由维护者改成版本号和日期。
- 发版由维护者执行：确认主线检查全部通过 → 改 `VERSION` 和 `CHANGELOG` → 推 `mindpool/release` → 检查 GitHub Release 的安装包 → 通知管理员在服务端登记。
- 服务端和客户端要兼容相邻版本：服务端先升级，客户端随后升级；强制升级只用于安全问题或协议不兼容。

## 10. 文档

- 用户能感知的改动，同一个合并请求里更新 `manual/` 对应章节。
- 新接口写进 `manual/05-接口参考.md`；新配置写进安装部署手册或管理员手册；新上报内容写进安全与隐私说明。
- 设计文档在私有库修改，不合并回公开分支。私有库的二开代码副本由维护者在每次合并后同步：

  ```bash
  # 私有库检出在单独的工作目录（git worktree add ../privdocs private-main）
  cd ../privdocs
  git fetch private && git merge private/main          # 先拿到别人改的设计文档
  git merge -X theirs --no-edit mindpool/main          # 再带上最新代码
  git push private private-main:main
  ```

## 11. 安全

- 不提交密钥、令牌、证书、内部地址、员工或客户数据；测试只用 `mindpool/ext/tests/e2e/` 里的模拟服务和假账号。
- 发现安全问题不要开公开 Issue，私下告知维护者；修复走私有分支，发布后再公开说明。
- 依赖：扩展只依赖上游已有的包（对象存储的签名等都用标准库自己实现）；新增依赖要在合并请求里说明理由，并通过依赖安全审计。

## 12. AI 编码会话的额外约定

- 一个会话只做一个 Issue；开工前拉最新主线，提交前再拉一次并解决冲突。
- 推送前跑完第 8 节的检查，并在合并请求里贴结果。
- 不直接推主线和发布分支；不合并自己的合并请求；不修改 CI 的必需检查。
- 发现另一个会话或开发者在改同一文件时，停下来在 Issue 里协调，不要各自强推。
