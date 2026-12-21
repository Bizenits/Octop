# Mindpool 任务工作台（第一版）

基于上游 [TencentCloud/Octop](https://github.com/TencentCloud/Octop) 1.0.3b12 的改造分支。第一版只做一件事：在 Octop 控制台里加一个**任务工作台**首页，体验对标 WorkBuddy / 豆包的"交任务、拿交付物"。

- **交任务：** 首页一个大输入框，选好专家，写下要的结果，点"交给 AI"（或 Ctrl/⌘ + Enter）。不用进对话页，任务在后台跑。
- **看进度：** 任务按"等你确认 / 进行中 / 已完成"三栏排开，进行中时每 4 秒刷新一次。点任务卡进入原来的对话页看完整过程。
- **拿交付物：** 右侧列出所有任务产出的文件（专家用写文件、发文件等工具产出的），一键下载。
- **常用任务模板：** 写周报、整理会议纪要、行业调研、分析表格数据、起草邮件，点一下填进输入框再改。
- 原控制台的其他页面（对话、专家、定时任务、知识库、设置等）全部保留，侧边栏最上面多了"任务工作台"。

## 怎么做到不改上游代码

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

## 试用（不用自己构建）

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

## 从源码构建

需要 Node.js 20+（本分支用 Node 22 构建验证过）。

```bash
bash mindpool/theme/scripts/build.sh
```

产物：

- `mindpool/theme/build/mindpool-workbench/`：主题目录，可直接拷到 `~/.octop/themes/mindpool-workbench/`
- `mindpool/theme/build/mindpool-workbench.zip`：在主题页上传用

`SKIP_TESTS=1` 可跳过类型检查和单元测试。

## 跟进上游

```bash
git remote add upstream https://github.com/TencentCloud/Octop.git   # 只需一次
git fetch upstream
git merge upstream/main
bash mindpool/theme/scripts/build.sh
```

单元测试里有一组专门检查覆盖层（`overlay/overlay.test.tsx`）：上游如果改了路由表或侧边栏的导出名，构建前的测试会直接报错，不会悄悄失效。

## 已知限制

- 首页一次只看当前选中专家的任务；换专家用页面上方的专家选择器。
- 交任务时还不能附文件；需要上传文件的任务，先交任务，再点任务卡到对话页里补文件。
- 交付物只能下载，预览要到对话页里看。
- 上游默认控制台上传主题会报 HTTP 422（`themesApi.upload` 用了强制 JSON 的 `request()`）。本主题用覆盖层 `overlay/themesApi.ts` 修了，默认控制台里仍需手动解压安装。
- 统一管理（服务端部署、OIDC 登录、工作/个人双模式）属于第二版。
