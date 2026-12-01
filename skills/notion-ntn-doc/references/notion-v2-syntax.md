# Notion-flavored Markdown（v2）语法与排坑手册

本手册对应 `Notion-Version: 2026-12-01` 默认的 `markdown_version: "v2"` 规范，收敛实测中影响渲染与 `old_str` 匹配的语法规则。

## 1. 表格控制：铺满页宽与列宽配比

Notion v2 区分两种表格写法，**同一张表严禁混用**：

- **管道表（Pipe Table）**：适合快速录入，单元格内 `|` 写成 `\|`。Notion 会按页面宽度**机械均分**各列：
  - 标准页宽总和约 `707px`（2 列约 `353.5×2`、3 列约 `235.67×3`、4 列约 `176.75×4`）。
  - 开启 Full width 后总和约 `1441px`（2 列 `720.5×2`、3 列 `480.33×3`、4 列 `360.25×4`）。
- **HTML `<table>`**：需要铺满页宽、按“左窄右宽”指定像素列宽、或设置单元格/整行底色时使用。

推荐全宽技术文档的多列表格写法（以 1441px 总宽、`221 + 320 + 900 = 1441` 配比为例，单元格采用与服务端 `GET` 回读一致的换行格式）：

```html
<table fit-page-width="true" header-row="true">
<colgroup>
<col width="221" />
<col width="320" />
<col width="900" />
</colgroup>
<tr>
<td>
字段
</td>
<td>
读取方
</td>
<td>
用途与约束
</td>
</tr>
<tr>
<td>
<code>task_id</code>
</td>
<td>
P、D
</td>
<td>
媒体身份标识；P 与 D 共用同一套构造算法
</td>
</tr>
</table>
```

注意事项：
- **行内限制与换行**：单元格内**只能放行内元素**，需要折行时写 `<br />`，不可嵌套段落、列表或代码块。
- **写糖与回读差异**：`fit-page-width="true"` 属于写入语法糖，Notion 在 `GET` 回读中不会保留该属性，且回读每个单元格通常呈现为 `<td>\n文本\n</td>`、`<th>` 也会被规范化为 `<td>`。构造 `update_content` 的 `old_str` 时必须以 `/tmp/ntn-page.md` 实际回读样式为准。
- **比较符不转义**：在 `<td><code>...</code></td>` 里直接写原始字符 `>=`、`<=`、`<`、`>`；写成 `&gt;=` 会被当作字面文本直接显示出来。

## 2. 加粗与中文标点（CommonMark flanking 规则）

v2 严格执行 CommonMark flanking delimiter 规则：当闭合 `**` 前紧邻标点（`”`、`：`、`）`、`)`、`。`）时，只有当闭合 `**` **后面紧跟空白、标点或行尾**才判定为合法闭合；一旦闭合 `**` **后面紧接中文汉字或字母**，整个加粗都会失败并保留字面量 `\*\*`。

常见翻车模式与改法（均已按 CommonMark 边界规则实测验证）：

| 易翻车写法（实测退化为 `\*\*`） | 失败原因 | 推荐安全写法 |
| --- | --- | --- |
| `**“P 主动推送给 E”**的` | 闭合 `**` 前为 `”`、后紧接汉字 `的` | `<b>“P 主动推送给 E”</b>的` |
| `**结论：**一旦发生` | 闭合 `**` 前为 `：`、后紧接汉字 `一` | `**结论**：一旦发生` 或 `<b>结论：</b>一旦发生` |
| `**校验（P）**时` | 闭合 `**` 前为 `）`、后紧接汉字 `时` | `**校验**（P）时` 或 `<b>校验（P）</b>时` |
| `**Model.forward()**方法` | 闭合 `**` 前为 `)`、后紧接汉字 `方` | `<b>Model.forward()</b>方法` |

**通用经验**：只要加粗内容以中文引号、括号、冒号开头或结尾，且外侧紧挨着汉字/字母/行内代码，直接用 `<b>...</b>` 包裹，100% 稳定。

## 3. 容器块与内联标签

Notion v2 对**子块容器标签**与**内联链接标签**的标题位置有明确区分：

- **子块容器标签**（`<toggle heading="h1|h2|h3|h4" color="...">`、`<quote>`、`<callout>`、`<li ...>`、`<column>`）：
  1. **标题/首段放在开标签的下一行**（不要跟在 `>` 同一行，也不要先空一行），也不可写成属性。
  2. **子块前隔一个空行**，子块直接写普通 Markdown（不要套 `<p>` 或 `>`）。
  3. **闭标签前不留空行**，避免尾部多出空段落。
- **内联链接/引用标签**（`<page url="...">标题</page>`、`<database ...>标题</database>`、`<file ...>说明</file>`）：标题放在同一行起止标签之间。

```markdown
<toggle heading="h2">
深入：协议字段与源码细节

第一段说明文本。

- 列表项一
- 列表项二
</toggle>
```

易错点：
- 禁止使用 `<details><summary>...</summary>...</details>`——那是 v1 语法，在 v2 会整段变成字面文本。
- 普通 `#` / `##` 标题块无法挂载子块；需要可折叠结构必须用 `<toggle heading="h1|h2|h3|h4">`。
- 无图标 Callout 省略 `icon` 属性即可：

```markdown
<callout color="blue_bg">
<b>核心提示：</b>正文第一段。

正文第二段。
</callout>
```

- 仅当需要显式空白占位段时才写 `<p />`；普通段落分隔直接用空行。

## 4. Mermaid 与数学公式

### Mermaid 安全写法

Notion 内置 Mermaid 渲染器对简写敏感，遵循以下三条可避免渲染报错：

1. 节点标签含 `()`、`/`、`:`、`<br/>` 或空格时，一律用双引号包裹：`P["Prefill (P)<br/>计算 KV"]`。
2. 多条出边逐条写，禁止 `&` 简写（写 `A --> B` 换行 `A --> C`，不写 `A --> B & C`）。
3. 边标签同样用双引号包裹特殊字符：`A -->|"1. 校验通过"| B`。

### 数学公式

- 行内公式用 `$...$`。
- 块级公式必须把 `$$` 单独放在前后两行，**禁止**同一行写 `$$x + y$$` 或使用 `\[...\]`。

## 5. 代码块外围围栏规则

若文档示例里本身包含三反引号 ```` ``` ````（例如编写教程或技能文档），外围代码块的反引号数量必须严格多于内部最长连续反引号数（通常用四反引号 ````` ```` ````` 包裹三反引号内容），避免代码块提前闭合。

## 6. 写入前静态自检脚本

将待推送内容保存为 `/tmp/ntn-draft.md` 后，执行以下 Python 脚本检查高发格式坑：

```bash
python3 - /tmp/ntn-draft.md <<'PY'
import re, sys

with open(sys.argv[1], encoding="utf-8") as f:
    md = f.read()

assert "<details" not in md, "v1 <details> is literal in v2; use <toggle heading=...>"
assert not re.findall(r'<td[^>]*>.*?<code>[^<]*&(?:gt|lt);.*?</code>', md, flags=re.S), "literal &gt;/&lt; inside <td><code>"

for m in re.finditer(r'<toggle\b[^>]*>[^\r\n]+', md):
    print("WARN toggle title should be on next line:", m.group(0))

for m in re.finditer(r'<toggle\b[^>]*>[ \t]*\r?\n[ \t]*\r?\n', md):
    print("WARN blank line after <toggle> opening tag:", repr(m.group(0)))

for m in re.finditer(r'\*\*([^\s*](?:[^*\n]*[^\s*])?)\*\*', md):
    inner = m.group(1)
    after = md[m.end():m.end() + 1]
    if re.search(r'[^\w\s`]$', inner) and re.match(r'\w', after):
        print("WARN risky closing ** (use <b>):", m.group(0) + after)

print("Check finished.")
PY
```
