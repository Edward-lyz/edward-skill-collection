---
name: notion-ntn-doc
description: 通过 ntn CLI 与 Notion Markdown v2 API 读取、局部补丁、重构并排查 Notion 页面排版与渲染问题。当用户提供 Notion 页面链接、提到 ntn，或要求阅读、改写、局部更新、重构、调试 Notion 文档（如表格列宽、callout、toggle、Mermaid）时使用。
---

# Notion 文档管理与排版（`ntn` + v2 Markdown）

通过本地 `ntn` CLI 与 Notion API（`Notion-Version: 2026-12-01` / Notion-flavored Markdown `v2`）读取、局部补丁、整页重构并校验 Notion 文档。

**关键约定**：`ntn pages get/edit` 与未指定版本的 `ntn api` 均默认发送 `2026-03-11`（v1），且 `pages edit` 仅支持整页覆盖。凡是精确读写、局部替换、`<table>` 排版及检查同步告警，统一显式加 `--notion-version 2026-12-01`。

## Step 1：前置检查与读取原文

1. 解析页面 ID：先截掉 URL 中的 `?…` 查询串与 `#…` 锚点，再取路径末尾 32 位 hex（如 `vit-server-4286540f3092814799b0cc699031a558?source=copy_link` → `4286540f-3092-8147-99b0-cc699031a558`，带或不带短横线均可）。
2. 若不确定本机鉴权或版本状态，先运行 `ntn whoami` / `ntn doctor`。注意 `ntn update` 曾出现仅输出版本号而不替换外置二进制的现象，升级后以 `ntn --version` 核实。
3. 拉取 `v2` 响应并提取可检索的纯 Markdown 原文（避免从 JSON 字符串里抄带 `\n` 转义的文本）：

```bash
ntn api "v1/pages/<PAGE_ID>/markdown" --notion-version 2026-12-01 > /tmp/ntn-page.json
python3 -c 'import json; print(json.load(open("/tmp/ntn-page.json", encoding="utf-8"))["markdown"], end="")' > /tmp/ntn-page.md
```

4. 校验 `/tmp/ntn-page.json`：确认 `truncated` 为 `false` 且 `unknown_block_ids` 为 `[]`。若为 `true`，说明页面接近全页记录上限或存在未加载子块，禁止盲目全页覆盖，应按 `unknown_block_ids` 分段拉取或仅编辑 `<unknown>` 标签之外的区域。涉及属性、父页面或确认子页面/数据库时，额外拉取 `ntn api "v1/pages/<PAGE_ID>" --notion-version 2026-12-01` 与评论列表。

**完成判据**：`/tmp/ntn-page.json` 与 `/tmp/ntn-page.md` 已就位，已确认 `truncated == false`、`unknown_block_ids == []`（或已划定安全的未截断编辑边界）。

## Step 2：选择写入方式并编写内容

写入接口为 `PATCH v1/pages/<PAGE_ID>/markdown`。`ntn api` 支持三种请求体来源：**stdin JSON**、`-d, --data <JSON|@PATH|@->`、以及**行内参数**（`path=value` / `path:=json`）；简单补丁可用行内参数或 `-d @-`，大型补丁建议写入 `/tmp/ntn-patch.json` 再配 `-d @/tmp/ntn-patch.json`。

根据改动范围选择唯一一个操作 `type`（完整负载模板与错误码见 [references/api-capabilities-and-pitfalls.md](references/api-capabilities-and-pitfalls.md)）：

- **`update_content`（局部修改默认首选）**：
  - `old_str` 必须**逐字拷贝自 `/tmp/ntn-page.md`**（Notion 回读会把行内代码存为 `<code>...</code>`、粗体存为 `<b>...</b>`、自定义宽度表格存为带换行的 `<table>` 且省略写糖属性 `fit-page-width`）。
  - 单条 `old_str` 默认必须全局唯一命中（多处命中需拆大上下文或显式设 `"replace_all_matches": true`）。
- **`insert_content`（定点插入）**：`position.type` 支持 `start` / `end` / `after_content` / `before_content`；其中锚点 `anchor` 也必须取自 `/tmp/ntn-page.md`，且从块首 Markdown 语法（如 `## `、`- `）起始并唯一匹配。
- **`replace_content`（整页重构）**：
  - `allow_deleting_content` 默认即为 `false`（会拒绝误删已有 `<page>` 或 `<database>`），仅当确实需要删除子页面/数据库时才显式置 `true`。
  - 超大页面或批量改动可在顶层加 `"allow_async": true` 走异步任务轮询，防止 HTTP 超时。

**技术文档成稿结构建议**（重构杂乱工程文档时采用）：
- 顶部放置简明核心结论 `<callout>` 与 `<table-of-contents />`。
- 先交代前置背景与系统分层边界（数据载体挂在哪个模块/进程层），再按执行链路顺序展开，避免行文中途频繁跳转源码或插播未铺垫的内部符号。
- 把环境变量、协议字段、源码路径索引与提交历史收口到文末参考手册表格；正文只保留理解机制所需的必要数值与核心符号，减少句子中间堆叠括号。

**完成判据**：已确定唯一操作 `type` 并备好待提交内容，且所有 `old_str` / `anchor` 均逐字复制自 `/tmp/ntn-page.md` 而非手写还原。

## Step 3：按 v2 语法规范排查高频陷阱

写入前必须对照 [references/notion-v2-syntax.md](references/notion-v2-syntax.md) 逐项核对以下 6 个最高发坑点（详细语法、像素配比与校验脚本见该手册）：

1. **折叠块用 `<toggle heading="h1|h2|h3|h4">`**，将标题放在**开标签的下一行**、开闭标签内侧不留空行；禁止 v1 的 `<details>`。
2. **标点或行内代码紧贴 `**...**` 时改用 `<b>...</b>`**，规避 CommonMark flanking 边界失败退化为字面量 `\*\*`。
3. **HTML `<td><code>...</code></td>` 内直接写原始 `>=` / `<`**，禁止写 `&gt;` / `&lt;`。
4. **无图标 Callout 写 `<callout color="...">` 省略 `icon`**；若覆盖已有带图标块导致残留，按 [references/api-capabilities-and-pitfalls.md](references/api-capabilities-and-pitfalls.md) 的两步 `<quote>` 置换法清除。
5. **Mermaid 含 `()` / `/` / `<br/>` 等特殊字符的节点标签加双引号**，且不用 `A --> B & C` 多目标简写。
6. **需非等分列宽或铺满页宽的表格使用 HTML `<table>` + `<colgroup>`**，不与管道表语法混用。

**完成判据**：上述 6 项逐条核对完毕，且待推送 Markdown 草稿已通过 `references/notion-v2-syntax.md` §6 静态自检，无断言失败或告警。

## Step 4：核实 API 能力边界与替代方案

以下两项需求 **Public API 与 `ntn` 当前均不支持直接参数控制**，切勿向接口传递未定义字段（Schema 证据与完整替代步骤见 [references/api-capabilities-and-pitfalls.md](references/api-capabilities-and-pitfalls.md)）：

- **页面全宽（Full width）**：写完后在 Notion UI 右上角 `···` 中开启 **Full width**；批量建页可先在 UI 配置全宽模板并通过 `template` 参数创建。
- **Mermaid / UML 只显示预览图（隐藏代码）**：`code` 块仅支持指定 `language: "mermaid"`（不支持 `"plantuml"`/`"uml"`），无视图切换字段。需写入后在 UI 切为 `Preview`，或本地预渲染为 PNG/SVG 后通过 `ntn files create` / `--file` 上传嵌入图片块。

**完成判据**：若涉及上述需求，已向用户或流程明确对应 UI 操作、模板或图片上传替代方案，未构造无效 API 字段。

## Step 5：回读验收与清理

每次 `PATCH` 后必须完成以下三项验收：

1. **分支核验写入状态**：
   - **同步写入**（未设 `allow_async: true`）：确认响应 JSON 中**不存在 `warnings` 字段**（`warnings` 仅在出现告警时返回；若出现 `no_match` / `unsupported_tag` 等必须修复重提）。
   - **异步写入**（`"allow_async": true`，返回 HTTP `202` `async_task`）：按返回间隔轮询 `status_url` / `GET /v1/async_tasks/<task_id>` 直至终态（异步模式**不返回 `warnings`**，必须靠下一步回读确认）。
2. **执行 `GET` 回读扫描**：重新运行 `ntn api "v1/pages/<PAGE_ID>/markdown" --notion-version 2026-12-01`，确认正文无意外 `\*`、`&gt;`/`&lt;`、`&amp;`、字面量 `<details>` 或残留 callout 图标。
3. **清理临时文件**：执行 `rm -f /tmp/ntn-*`，删除本次产生的所有 JSON、草稿与补丁临时文件。

**完成判据**：同步无 `warnings`（或异步任务已达成功终态）、`GET` 回读扫描零异常，且 `/tmp/ntn-*` 已清理干净。
