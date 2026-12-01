# `ntn` CLI 与 Notion API 能力边界及排坑实录

本文件记录基于 `ntn 0.23.25` 与 Notion API `2026-12-01` 实测与 OpenAPI 规范核验确认的行为、边界与绕过方案。

## 1. `ntn` CLI 实操注意点

### 1.1 `ntn pages`（v1）vs `ntn api`（v1 默认 → 需显式升级 v2）

| 命令路径 | 默认 `Notion-Version` | 编辑粒度 | 适用场景 |
| --- | --- | --- | --- |
| `ntn pages get <id>` | `2026-03-11`（v1） | 读取全文 + frontmatter | 快速看大致内容，或 `--json` 看 `truncated` |
| `ntn pages edit <id>` | `2026-03-11`（v1） | **仅支持整页覆盖** | 简单纯文本整页覆盖 |
| `ntn api "v1/pages/<id>/markdown"` | **`2026-03-11`（v1）** | 默认仍走旧版 | 易误踩点：不加版本头也会返回 v1 |
| `ntn api "v1/pages/<id>/markdown" --notion-version 2026-12-01` | 显式 `2026-12-01`（v2） | `update_content` / `insert_content` / `replace_content` | **生产推荐**：精确局部补丁、表格属性、读取 `warnings` |

### 1.2 `ntn api` 与文件上传命令细节

- **请求体传递方式**：`ntn api` 支持三种 JSON 请求体来源——**stdin JSON**、`-d, --data <JSON|@PATH|@->`、以及**行内参数**（`path=value` 赋值字符串，`path:=json` 赋值强类型 JSON）。
- **`-f` 与 `--file` 区分**：`ntn api` 没有 `-f` 短参数（传入直接以退出码 `2` 报错）；上传本地文件应使用 `ntn files create` 或 `ntn api ... --file <PATH>`（multipart `file` 表单字段）。
- **本地图片/附件上传流程**（用于需要预渲染上传图片的场景）：
  - 高层命令：`ntn files create --json --filename diagram.png --content-type image/png < /tmp/ntn-diagram.png`（或 `--external-url <HTTPS_URL>`）直接创建并上传。
  - 底层 API：`POST /v1/file_uploads` 获取 `file_upload_id` 后，执行 `ntn api "v1/file_uploads/<UPLOAD_ID>/send" --notion-version 2026-12-01 --file /tmp/ntn-diagram.png`。
- **离线/内置查阅端点规范**：无需猜测字段，直接查看缓存 OpenAPI 与官方文档：
  - `ntn api v1/pages/id/markdown -X PATCH --docs`
  - `ntn api v1/pages/id/markdown -X PATCH --spec`
  - `ntn api v1/pages/id -X PATCH --spec`
- **`ntn update` 假更新现象**：在部分安装方式下，`ntn update` 会输出类似 `0.23.25 0.23.31 true` 但不实际替换外置二进制，每次升级后以 `ntn --version` 核实。

## 2. `PATCH /v1/pages/{page_id}/markdown` 负载与报错

### 2.1 局部替换：`update_content`

```json
{
  "type": "update_content",
  "update_content": {
    "allow_deleting_content": false,
    "content_updates": [
      {
        "old_str": "从 /tmp/ntn-page.md 精确复制的片段（含 <code> / <b> / <table> 标签）",
        "new_str": "替换后的 Markdown v2 文本"
      }
    ]
  }
}
```

关键细节：
- **必须先 `GET` 再构造 `old_str`**：Notion 存储后把行内代码转为 `<code>...</code>`、粗体转为 `<b>...</b>`、带列宽表格转为省略了 `fit-page-width` 且单元格带换行的 `<table>...</table>`。直接手写 Markdown 作为 `old_str` 几乎必不匹配。
- **同步 `warnings` 行为**：同步更新完全干净时，响应 JSON **不包含 `warnings` 字段**（从不返回 `null`）。若批量 `content_updates` 中部分未命中而至少一条生效，接口仍返回 HTTP 200 并附带 `warnings` 数组（如 `no_match`、`unsupported_tag`）；若全部未命中则返回 `400 validation_error`。
- **已废弃指令**：`replace_content_range` 与 `"markdown_version": "v1"` 在 `2026-12-01` 均直接返回 `400 validation_error`。

### 2.2 按锚点插入：`insert_content`

```json
{
  "type": "insert_content",
  "insert_content": {
    "content": "## 新增章节\n\n正文内容。",
    "position": {
      "type": "after_content",
      "anchor": "## 上一节标题"
    }
  }
}
```

`position.type` 支持 `start`、`end`、`after_content`、`before_content`；`anchor` 必须取自 `/tmp/ntn-page.md`，从某个块的起始 Markdown 语法开始并在全页唯一匹配。

### 2.3 整页覆盖：`replace_content` 与大文档上限

```json
{
  "type": "replace_content",
  "replace_content": {
    "new_str": "完整 v2 Markdown 正文",
    "allow_deleting_content": false
  }
}
```

关键边界：
- **子页面/数据库删除保护**：`allow_deleting_content` 默认即为 `false`，若 `new_str` 遗漏现有 `<page>` 或 `<database>` 标签，接口拒绝执行并返回 `validation_error` 列出受影响项；只有确需删除子页面时才设 `true`。
- **记录数与整页大小上限**：Notion 整页加载上限约 **20,000 records**（超限会置 `truncated: true`，未加载内容显示为 `<unknown>` 标签并伴随 `additional_data.limit_kind == "page_record_count"`），写入校验同样按**整页总规模**计算而非只算本次 diff。若触及限制需将部分章节拆分到子页面。
- **异步模式（`allow_async: true`）**：大页改写可在顶层设 `"allow_async": true` 避免请求超时，接口立即返回 HTTP `202` `async_task` 对象，随后按 `poll_after_seconds` 轮询 `status_url` / `GET /v1/async_tasks/<task_id>`。注意**异步更新不返回 `warnings`**，完成后务必重新 `GET` 回读正文验收。

## 3. 清除 `<callout>` 残留图标的坑与解法

**现象**（在实时页面改写中实测发现）：页面里原本有带 emoji 的 `<callout icon="💡" color="green_bg">`。即便在 `replace_content` 里删掉 `icon` 属性写成 `<callout color="green_bg">`，Notion 服务端块级 diff 复用原块 ID 后，旧的 emoji 图标依然保留。

**无效尝试**（已在 OpenAPI Schema 与线上响应核实）：Blocks API `PATCH /v1/blocks/<block_id>` 的 `pageIconRequest` 为不含 `null` 分支的 `oneOf`，传 `{"callout": {"icon": null}}` 会返回 HTTP 400：
`body.callout.icon should be an object or undefined, instead was null`。

**绕过解法**（通过 `update_content` 销毁并重建为无图标新块）：

1. 第一步 `PATCH`：把目标 `<callout icon="..." color="...">...</callout>` 替换为 `<quote color="...">...</quote>`（保留原正文）。
2. 第二步 `PATCH`：把 `<quote color="...">...</quote>` 替换回 `<callout color="...">...</callout>`（不带 `icon` 属性）。

## 4. 公开 API 能力边界与工程替代方案

以下结论均基于 Notion `2026-12-01` OpenAPI 规范核实：

| 需求 | Public API / `ntn` 支持度 | 规范依据 | 可行替代方案 |
| --- | --- | --- | --- |
| **表格铺满页宽 + 自定义列宽** | **支持** | v2 支持 `<table fit-page-width="true">` 与 `<colgroup><col width="..." /></colgroup>` | 直接在 Markdown v2 写入 HTML `<table>` |
| **页面全宽（Full width）** | **不支持** | `PATCH /v1/pages/{id}`（`additionalProperties: false`）仅允许 `cover, erase_content, icon, in_trash, is_archived, is_locked, notifications, properties, template`；`POST /v1/pages` 仅多 `allow_async, children, content, markdown, markdown_version, parent, position`，均无宽度字段 | 1. 现有页面在 Notion UI `···` → 开启 **Full width**<br/>2. 批量建页先在 UI 建全宽模板，通过 `POST /v1/pages` 的 `template` 参数继承 |
| **Mermaid / UML 只看预览图（隐藏代码）** | **不支持** | `code` 块 Schema 仅允许 `rich_text`、`language`（90 项枚举含 `"mermaid"`，不含 `"plantuml"`/`"uml"`）、`caption`，无视图模式字段 | 1. 写入 Mermaid 块后在 UI 左上角将视图切为 `Preview`<br/>2. 若需无源码展示或 PlantUML/UML，本地用 `mmdc`/PlantUML 渲染为 PNG/SVG，通过 `ntn files create`（或 `file_uploads/send --file`）上传后嵌入图片块 |
