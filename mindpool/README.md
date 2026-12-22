# Mindpool：基于 Octop 的本地 AI 工作台

基于上游 [TencentCloud/Octop](https://github.com/TencentCloud/Octop) 1.0.3b12 的改造分支，不改上游代码：后端是一个 Octop 扩展（`mindpool/ext`），前端是一个主题（`mindpool/theme`）。分批计划见 [ROADMAP.md](ROADMAP.md)。员工用的话从“第二批”看起：服务端部署好，电脑上装客户端即可。

## 品牌：全部显示为 Mindpool

用的是 2026-12-22 的品牌元素包（`mindpool/brand/`：矢量母版、网页和 PWA 图标、桌面图标、托盘图标、吉祥物）。上游代码一行不改，品牌在构建时盖上去：

- **网页 / 主题：** `mindpool/theme/scripts/build.sh` 构建完后跑 `mindpool/brand/apply.py`，把 favicon、横竖版 logo、PWA 图标、吉祥物换成 Mindpool 的（文件名不变），再把界面上能看到的单词 “Octop” 换成 “Mindpool”。类名、`X-Octop-*` 请求头、`OCTOP_*` 环境变量这类代码里的名字不动，脚本会检查换完后它们一个没少、界面上一个 “Octop” 也不剩，否则构建失败。上游的吉祥物动画（`.webm`）没有对应的 Mindpool 版本，直接去掉，界面用静态图。
- **桌面客户端：** 启动页、出错页的 logo 和标题，窗口标题、托盘提示、“关于”对话框都换成 Mindpool（`mindpool/desktop/brand-plugin.ts` 在打包时替换）；安装包、程序图标、托盘图标用品牌包里的图标，Windows 的 `.ico` 由 512 像素图标生成。


## 客户端升级：只从公司服务器拿新版本

- **版本号：** Mindpool 客户端用自己的版本号，从 **1.1.0** 起算（高于它基于的 Octop 1.0.3b12，已装的客户端能正常升上来）。推 `mindpool-v1.1.0` 这样的标签就打这个版本的安装包；手动跑打包流程时用 `mindpool/VERSION` 里的号。
- **管理员发布：** 服务端“入网管理 → 客户端版本”：新建版本 → 每个平台上传安装包（或填一个 https 下载地址和它的 SHA-256）→ 发布。打开“强制升级”后，低于这个版本的客户端一打开就弹窗要求升级，不升级只能退出。
- **客户端检查：** 设置里的“检查更新”和侧边栏的升级提示都改成问公司服务器（个人模式也一样），不再连 Octop。下载后先核对 SHA-256，对不上就不装。没设置公司服务器地址时，检查更新会提示先设置。
- **服务端自己：** 上游“从 PyPI 升级 Octop”的按钮在 Mindpool 里被拦住（会把 Mindpool 换回原版 Octop），服务端升级靠换新的 Docker 镜像。
- **验证：** `mindpool/ext/tests/e2e/releases.sh` 覆盖新建、上传、外部地址、发布、清单、免登录下载并核对、员工访问管理接口被拒、拦截上游升级；客户端的地址选择、下载核对、强制升级判断有 4 个测试；真跑客户端时弹出了强制升级框，“检查更新”拿到了公司服务器上的 1.1.0。
- **还没在真机上走完的：** 下载安装包并替换安装这一步沿用上游流程，这里没法在 Windows、macOS 上实际装一遍，请用新安装包试一次升级。

## 第三批：工作过程全文记录

工作模式里每一轮 AI 工作都整理成一条“工作记录”上传到公司服务端，用于知识积累、过程资产沉淀和能力评估参考。

- **记什么：** 员工的问题、AI 的回答和思考过程、每次工具调用（参数和结果）、这一轮 AI 新建或修改的文件（新建附全文，修改附差异）、项目、模型、Token、耗时、是否被撤销。
- **记录级别：** 管理员在“入网管理 → 策略”里选：元数据（谁、何时、模型、Token）/ 摘要（再加标题、问题和回答的开头、工具和文件名）/ 全文（默认）。服务端收到后会按当前级别再裁一遍，员工电脑发多了也存不进去。
- **本机脱敏：** 上传前在员工电脑上把私钥、各类 API 密钥、令牌、`password=…` 这类密码、身份证号、通过校验的银行卡号换成 `[已脱敏:类型]`。管理员可以加公司自己的正则规则（例如项目编号）。
- **先告知、后使用：** 员工第一次进工作模式会看到一段说明（管理员可改文字），点“我已了解”之前不能用 AI；确认之后才开始记录，之前的对话不上传。说明文字或记录级别一改，所有人要重新确认。每次确认都在服务端留记录。
- **离线不丢：** 记录先进本机队列（`~/.octop-work/mindpool/records.db`），连上服务端后补传，传成功才删。
- **谁能看：** 员工在公司服务端的“我的工作记录”里看自己的全部记录，可搜索、点开看全文。管理员在“入网管理 → 工作记录”里按人搜索查看。管理员每次看列表、打开一条都会记在“查看留痕”里，同一页还有员工确认说明的记录。
- **保存期限：** 默认 365 天，到期自动删除，可改，0 表示一直保留。

### 第三批验证

- `mindpool/ext/tests/e2e/records.sh`（配 `up.sh`、`enroll.sh`）：确认前 AI 调用被拒、确认后全文记录上传、文件内容和工具参数里的密钥已脱敏、员工只能看自己的、员工访问管理接口被拒（403）、查看留痕、改成摘要级别后要求重新确认且不再存文件内容，全部通过。
- `mindpool/ext/tests/test_records.py`：脱敏、三档级别裁剪、对话行整理成记录、本机队列，5 个测试。
- 浏览器里走了一遍：工作模式弹出确认框并挡住使用、员工“我的工作记录”列表和详情、管理员工作记录、查看留痕、策略页保存后记录设置不丢。

### 第三批的默认决定和限制

- 只有管理员能看别人的记录；按部门授权主管查看要等第 8 批的部门和用户组。
- 记录按“轮”整理，要等这一轮结束十几秒后才进队列，大约每分钟上传一次。
- 二进制文件和超过 64 KB 的文本只记路径、类型、大小，不传内容。
- 个人模式不记录；个人模式接入公司是第 7 批。

## 第二批：装客户端、用公司账号登录、一键切换模式

服务端装好后，员工在自己电脑上装 **Mindpool 桌面客户端**。打开时直接进工作模式，点“用公司账号登录”，在浏览器里用公司账号（钉钉、飞书、企业微信或公司统一账号 OIDC，以服务端开通的为准）登录、点“允许”，浏览器自动跳回客户端，就连上了公司。个人模式和工作模式在侧边栏“切换模式”里一键切换。

- **桌面客户端：** 就是上游 Octop 的 Electron 桌面程序，自带 Python 运行时，员工不用装任何东西。Mindpool 只换了启动入口（`mindpool/desktop/main/entry.ts`）、程序名和附带的主题与扩展，上游 `desktop/` 下的文件一个没改。
- **单点登录入网：** 客户端向服务端要一个入网请求，并附上本机的回环地址（`http://127.0.0.1:<端口>/…`）。员工在浏览器里登录、点“允许”后，服务端把浏览器送回这个本机地址，带一个一次性确认值；客户端拿着它才换得到设备令牌。所以登录必须是在这台电脑的浏览器里完成的，链接被转发给别人也没用。用手机或别的电脑批准的老办法（入网码）还在，作为后备。
- **登录后回到原页面：** 上游登录完总是跳到对话页。主题加了一层，把“批准电脑入网”页记在本标签页里，登录（含单点登录跳转）回来后自动回到这一页。
- **工作模式免向导：** 桌面客户端第一次进工作模式时，自动完成上游初始化向导（默认本地数据库、桌面内置的 local 账号、不配模型——模型由公司下发），也不弹上游的新手导览。个人模式仍走上游原来的向导，自己配模型。
- **一键切换：** 两种模式是两个互不相通的 Octop 实例：个人用 `~/.octop`，工作用 `~/.octop-work`，浏览器存储也分开。切换时客户端自己重启进另一个模式（几秒），下次打开停在上次的模式。
- **IT 预置服务器地址：** 打安装包时可以把公司服务器地址写进去（见下面“打安装包”），员工就不用填，也改不了。
- **停用：** 管理员在服务端停用某台电脑后，客户端下一次同步就锁住工作模式，要重新登录入网；个人模式不受影响。

### 部署服务端

```bash
bash mindpool/theme/scripts/build.sh
docker compose -f mindpool/deploy/docker-compose.yml up -d --build
```

镜像以上游 Octop 镜像为底，加上 Mindpool 扩展（服务端角色）和主题，数据在 `mindpool/deploy/data`。打开 `http://<服务器>:8088` 建管理员，然后：

1. 侧边栏**单点登录**页里开通公司单点登录（OIDC、钉钉、飞书、企业微信任选）。第一次用公司账号登录的员工会自动建账号。
2. **模型配置**里配一个 OpenAI 协议的模型。
3. 生产环境放在 HTTPS 后面，把对外地址告诉员工或写进安装包。

不用 Docker 的话，仍可用第一批的 `mindpool/bin/mindpool server`。

### 打安装包

安装包由 GitHub Actions 打（`.github/workflows/mindpool-desktop.yml`）。fork 出来的仓库默认关着 Actions，先在仓库的 **Actions** 页点一次启用。产品设计文档另存在私有仓库，需要时找仓库管理员授权。之后每推一个 `mindpool-v` 开头的版本标签（例如 `mindpool-v0.2.0`），就会自动打 macOS（Apple 芯片）、Windows、Linux 三个包。想把公司服务器地址写进安装包，或者挑平台，用 **Run workflow** 手动跑（这个按钮要等工作流文件进了仓库默认分支才出现）。跑完在这次运行的 Artifacts 里下载：macOS 是 `.dmg`，Windows 是 `.exe`，Linux 是 `.deb`。安装包没有签名，macOS 第一次打开要在“系统设置 → 隐私与安全性”里点“仍要打开”，Windows 会提示“未知发布者”。

本地开发时可以直接跑客户端（macOS / Linux）：

```bash
bash desktop/src/scripts/make-dev-runtime.sh            # 用仓库的 .venv 当运行时
bash mindpool/theme/scripts/build.sh
cd desktop/src && pnpm install
OCTOP_PORTABLE_DIR=$PWD/.dev-runtime \
OCTOP_DASHBOARD_DIR=$PWD/../../mindpool/theme/build/mindpool-workbench/dist \
MINDPOOL_THEME_DIR=$PWD/../../mindpool/theme/build/mindpool-workbench \
  pnpm exec electron-vite build --config ../../mindpool/desktop/electron.vite.config.ts && \
OCTOP_PORTABLE_DIR=$PWD/.dev-runtime \
OCTOP_DASHBOARD_DIR=$PWD/../../mindpool/theme/build/mindpool-workbench/dist \
MINDPOOL_THEME_DIR=$PWD/../../mindpool/theme/build/mindpool-workbench \
  ./node_modules/electron/dist/electron .
```

### 第二批验证

- `python mindpool/ext/tests/e2e/sso_flow.py`（配 `up.sh` 和模拟身份服务 `fake_oidc.py`）：单点登录入网 10 项，含伪造确认值被拒、跳转不能重放。第一批的 18 项也重跑通过。
- 在模拟显示器里真跑打好的 Linux 客户端：自动跳过向导 → 用公司账号登录 → 浏览器里允许 → 客户端显示已连接；个人 ⇄ 工作来回切换；管理员停用后客户端立刻锁住。
- 主题 35 个单元测试，客户端模式逻辑 5 个测试。
- macOS、Windows 安装包只写好了自动构建流程，这里没法实际打包和安装，第一次请在 Actions 里跑一遍。

### 第二批的默认决定和限制

- 切换模式是重启客户端，要等几秒；两个模式不能同时开着。
- 客户端没有签名，系统会提示来源未知。
- 浏览器里跳回本机地址时，个别公司浏览器策略可能拦截访问 `127.0.0.1`；那时用“在手机或别的电脑上批准”的入网码方式。
- 上游设备凭据在没有系统钥匙串的 Linux 上只存在内存里；macOS、Windows 不受影响。

---

## 第一批：在自己的文件夹里干活（工作模式）

一台电脑上跑两个 Octop：**个人模式**（原来的 `~/.octop`，什么都不变）和**工作模式**（`~/.octop-work`）。工作模式连公司的 **Mindpool 服务端**，模型和密钥都在服务端，本机只拿一张设备令牌。

- **入网：** 第一次打开工作模式，页面上显示一个 8 位入网码。员工在公司服务端的批准页登录（用服务端已有的登录方式，可接 OIDC），输入入网码、点批准，几秒后本机就入网了。管理员可以随时停用一台电脑，停用后本机立刻锁住，要重新入网。
- **配置下发：** 入网后本机自动拉公司配置：能用哪些模型、默认模型、每日额度、记录级别、哪些操作要先问人（默认"删除"要先问）。模型设置被锁定，员工不能自己加模型或改密钥。
- **建项目 = 选一个文件夹：** 在"项目"页选本机一个文件夹，就建好一个项目。AI 先把文件夹扫一遍，给出开场摘要（有哪些类型的文件、关键文件）。不允许选磁盘根目录、家目录、系统目录，也不允许和已有项目重叠。
- **AI 只在文件夹里读写：** 用上游的文件系统后端把读写限制在文件夹内，`..` 和符号链接逃逸都会被拒，项目里关掉了浏览器、截屏、改环境变量等工具。删除文件会先弹确认。
- **时间线、成果、变更：** 右侧三栏：成果（这次 AI 新建或改过的文件，可直接打开或在文件夹里显示）、变更（每一轮改了哪些文件，点开看 diff）、检查点（按轮撤销）。
- **撤销一轮：** 把这一轮改过的文件恢复原样。如果你在 AI 之后自己又改过某个文件，会列出来让你勾选是否覆盖，不勾就不动它。
- **会话登记与调用票据：** 每个对话第一次调模型前，本机先向服务端登记会话、拿一张 12 小时的调用票据。网关只认"设备令牌 + 有效票据"，少一样都拒绝。服务端管理页能按人、按项目（项目名只上报代号，如 `P-48a994ac`）看调用次数和用量。
- **离线：** 连不上公司服务器时，状态栏显示离线，这一轮不会发出，连上后重新发送即可。已有文件照常能看。

### 试用（macOS / Linux）

1. 按上游 README 装好 Octop 1.0.3b12 或更新版本（装在 `~/.octop/venv`）。
2. 拿到本分支代码，再准备主题：用现成的主题包 `mindpool-workbench.zip` 就解压到源码里，不用自己构建（也可以按下面"从源码构建"自己构建）：

   ```bash
   unzip -o mindpool-workbench.zip -d mindpool/theme/build/mindpool-workbench
   ```

   然后装扩展：

   ```bash
   mindpool/bin/mindpool install
   ```

3. 起公司服务端（试用可以在同一台电脑上起）：

   ```bash
   mindpool/bin/mindpool server            # http://127.0.0.1:8090
   ```

   第一次打开按向导建管理员，在"设置 → 模型"配一个 OpenAI 协议的模型（Azure 暂不支持走网关），在"用户"里给员工建账号。
4. 另开一个终端，起工作模式：

   ```bash
   mindpool/bin/mindpool work --server http://127.0.0.1:8090   # http://127.0.0.1:8089
   ```

   第一次打开按向导建本机账号。进"工作模式"页能看到入网码；用员工账号登录服务端，打开 `http://127.0.0.1:8090/mindpool/enroll`，输入入网码批准。以后再启动只要 `mindpool/bin/mindpool work`。
5. 回到工作模式，进"项目"页，选一个文件夹，开始交代任务。
6. 个人模式照旧：`mindpool/bin/mindpool personal` 或原来的 `octop run`。

服务端管理员打开 `/mindpool/admin` 可以看设备、会话和用量，改公司配置，停用设备。

### 第一批的默认决定

规划里留着的几个问题，第一批先按下面的默认做，之后可改：

- **身份认证：** 不在客户端做 OIDC，用"设备码入网"：员工在服务端网页登录后批准。服务端用什么登录方式（本地账号或 OIDC）由服务端自己配置。
- **记录级别：** 默认 `summary`，上报会话标题、项目代号和用量，不上报对话内容；可改成只报 `metadata`。
- **要先问人的操作：** 默认只有"删除"。
- **网关：** 只转 OpenAI 协议的服务端模型；公司配置里没列模型时，自动开放服务端全部 OpenAI 协议模型。
- **项目文件夹：** 工作区放在上游默认位置（文件夹下的 `.octop/`）。

### 绕开的上游问题

这些都在扩展里绕开了，没有改上游代码，适合以后给上游提问题：

1. 扩展的 `on_startup` 在 `configure_app` 之前执行，两边都要能初始化运行时。
2. 文件系统后端（`virtual_mode`）下，harness 检查 `.bootstrapped` 标记时把宿主绝对路径又映射进虚拟根，结果在项目文件夹里建出嵌套目录 `<项目>/<宿主路径>/.octop/...`，而且开场引导每轮都重跑。扩展用 `upstream_fixes.py` 让检查同时认宿主绝对路径，并在建项目时预先写好标记。
3. 按专家设置的 `config.security` 审批覆盖不生效，只能用全局安全策略（扩展按公司配置写全局策略）。
4. 文件系统后端的专家，按轮撤销（rewind apply）会 500：快照里记的是宿主路径。扩展自己做了撤销接口，复用上游的判定和恢复逻辑。
5. 会话请求头（`session_header`）只对 magpie / opencode 开放，扩展给网关模型打开了。
6. 默认控制台上传主题报 HTTP 422（见下面"任务工作台"）。

### 已知限制

- 用启动脚本时，两个模式各开一个浏览器标签页（第二批的桌面客户端里可以一键切换）。
- 浏览器里不能直接弹系统的选文件夹对话框，项目页用的是本机目录浏览器；"打开 / 在文件夹中显示"只在本机访问（127.0.0.1）时可用。
- 离线时本轮出错的提示还是上游的通用文案（"模型服务暂时不可用"），状态栏会显示离线。
- 知识库、交互记录看板、数字分身、画像在后面几批。

### 开发者验证

```bash
bash mindpool/ext/tests/e2e/up.sh                              # 起假模型 + 服务端 + 工作实例
bash mindpool/ext/tests/e2e/scenario.sh                        # 18 项端到端检查
```

---

## 任务工作台（第一版，个人模式首页）
基于上游 [TencentCloud/Octop](https://github.com/TencentCloud/Octop) 1.0.3b12 的改造分支。第一版只做一件事：在 Octop 控制台里加一个**任务工作台**首页，体验对标 WorkBuddy / 豆包的"交任务、拿交付物"。

- **交任务：** 首页一个大输入框，选好专家，写下要的结果，点"交给 AI"（或 Ctrl/⌘ + Enter）。不用进对话页，任务在后台跑。
- **看进度：** 任务按"等你确认 / 进行中 / 已完成"三栏排开，进行中时每 4 秒刷新一次。点任务卡进入原来的对话页看完整过程。
- **拿交付物：** 右侧列出所有任务产出的文件（专家用写文件、发文件等工具产出的），一键下载。
- **常用任务模板：** 写周报、整理会议纪要、行业调研、分析表格数据、起草邮件，点一下填进输入框再改。
- 原控制台的其他页面（对话、专家、定时任务、知识库、设置等）全部保留，侧边栏最上面多了"任务工作台"。

### 怎么做到不改上游代码

Octop 的主题是一整套前端。这个分支**没有改动 `dashboard/` 和 `src/` 下的任何文件**，所有改动都在 `mindpool/` 目录里：

```text
mindpool/theme/
├── theme.json              主题清单（id: mindpool-workbench）
├── vite.config.ts          复用上游 dashboard 的构建配置，去掉 PWA，输出到 build/
├── overlayPlugin.ts        构建时把上游 5 个模块替换成下面的覆盖层
├── overlay/
│   ├── routes.tsx          加 /home 路由，"/" 改为跳到 /home
│   ├── sidebarNav.tsx      侧边栏顶部加"任务工作台"
│   ├── sidebarNavLayout.ts 侧边栏自定义时不保存这一项（服务端只认上游的键）
│   ├── sw-register.ts      主题不注册 Service Worker（上游主题文档要求）
│   └── themesApi.ts        修上游主题上传按钮的 422
├── src/TaskWorkbench/      工作台页面、任务模型、提交任务
├── src/i18n.ts             中英文文案
└── scripts/build.sh        类型检查 + 单元测试 + 构建 + 打包 ZIP
```

覆盖层都是"先原样导出上游模块，再覆盖一两个函数"，所以合并上游新版本时基本不会冲突。工作台只用上游已有接口：建会话、对话 WebSocket 发一条消息（断开后服务端继续执行）、会话列表里的 `turn_active` / `awaiting_user` / `artifact_refs`、工作区下载。服务端不用装任何扩展。

### 试用（不用自己构建）

1. 按上游 README 安装 Octop（macOS / Linux）：

   ```bash
   curl -fsSL https://download.octop.cloud/octop/scripts/install.sh | bash
   ```

   打开新终端，运行 `octop run`，浏览器打开 http://127.0.0.1:8088 ，按向导建管理员账号，并在"设置 → 模型"里配一个模型，在"专家"页启动一个专家。已经装好 Octop 1.0.3b12 或更新版本的话跳过这一步。
2. 把主题包解压到 Octop 的主题目录。上游 1.0.3b12 默认控制台的"上传"按钮有个问题（发出的请求格式不对，服务端回 HTTP 422），所以先用手动解压：

   ```bash
   mkdir -p ~/.octop/themes/mindpool-workbench
   unzip -o mindpool-workbench.zip -d ~/.octop/themes/mindpool-workbench
   ```

   Windows（PowerShell）：

   ```powershell
   Expand-Archive mindpool-workbench.zip -DestinationPath "$HOME\.octop\themes\mindpool-workbench" -Force
   ```

   设置过 `OCTOP_HOME` 的话，换成 `$OCTOP_HOME/themes/mindpool-workbench`。解压后这个目录里应该直接有 `theme.json` 和 `dist/`。
3. 打开 **应用设置 → 主题**（地址 `/admin/advanced?tab=themes`），对"Mindpool 任务工作台"点 **使用**，刷新页面，就会落到任务工作台首页。启用本主题后，主题页的"上传"按钮已修好，以后的新版本可以直接上传。
4. 想换回原版：在同一页对"Octop Default"点使用。主题坏了打不开页面时，把 `~/.octop/config.json` 里的 `"theme"` 改回 `"default"`，或用 `OCTOP_THEME=default octop run` 启动。

### 从源码构建

需要 Node.js 20+（本分支用 Node 22 构建验证过）。

```bash
bash mindpool/theme/scripts/build.sh
```

产物：

- `mindpool/theme/build/mindpool-workbench/`：主题目录，可直接拷到 `~/.octop/themes/mindpool-workbench/`
- `mindpool/theme/build/mindpool-workbench.zip`：在主题页上传用

`SKIP_TESTS=1` 可跳过类型检查和单元测试。

### 跟进上游

```bash
git remote add upstream https://github.com/TencentCloud/Octop.git   # 只需一次
git fetch upstream
git merge upstream/main
bash mindpool/theme/scripts/build.sh
```

单元测试里有一组专门检查覆盖层（`overlay/overlay.test.tsx`）：上游如果改了路由表或侧边栏的导出名，构建前的测试会直接报错，不会悄悄失效。

### 已知限制

- 首页一次只看当前选中专家的任务；换专家用页面上方的专家选择器。
- 交任务时还不能附文件；需要上传文件的任务，先交任务，再点任务卡到对话页里补文件。
- 交付物只能下载，预览要到对话页里看。
- 上游默认控制台上传主题会报 HTTP 422（`themesApi.upload` 用了强制 JSON 的 `request()`）。本主题用覆盖层 `overlay/themesApi.ts` 修了，默认控制台里仍需手动解压安装。
- 统一管理（服务端部署、OIDC 登录、工作/个人双模式）属于第二版。
