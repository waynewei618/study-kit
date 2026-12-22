# Markdown 公式与流程图书写规范

本文件记录 Markdown 数学公式与图表围栏的通用写法，兼顾 MarkText 0.19.1（内嵌 KaTeX 0.16.47）、VS Code 与 Obsidian，同时补充 `study_kit.render_docx_print` 的打印稿转换规则。

## 数学公式

### 版本基线

KaTeX 0.16.47 原生支持大量关系符与 amsmath 环境，以下常用命令均可直接使用：

- `\coloneqq`（≔）、`\triangleq`（≜）、`\Coloneqq`、`\eqcolon`、`\dblcolon`。
- `\implies`（⟹）、`\iff`、`\Longrightarrow`。
- `\boldsymbol{\mu}`、`\boldsymbol{\Sigma}`、`\mathbf{v}`。
- `\mathring{g}`、`\mathcal`、`\mathbb` 等。

> 如需确认某个命令是否被当前 MarkText 内嵌 KaTeX 支持，可在其安装目录的 `resources/app.asar` 中检索对应命令名。

### 通用规则

1. **禁止使用 LaTeX 工程里的自定义宏。** Markdown 渲染器不加载 `\newcommand` 定义，自定义宏必须展开为标准命令组合（如 `\mubf` → `\boldsymbol{\mu}`）。
2. **`throwOnError` 默认开启：遇到不支持的命令，整块公式渲染失败。** 不确定命令是否支持时，改用基础命令组合。受 `trust=false` 限制，`\includegraphics` 等有副作用的命令在公式内不可用。
3. **块级公式必须作为独立段落，不要写成 `$$公式$$`：** 开头 `$$` 前一行、闭合 `$$` 后一行都必须为空行，不能紧贴正文、标题、列表项或 Callout 文本。

   ```markdown
   体渲染权重定义为：

   $$
   w_i = T_i \left(1 - \exp(-\sigma_i \delta_i)\right)
   $$

   下一段正文从这里开始。
   ```

4. **禁止在列表、Callout 等缩进上下文内使用块级公式 `$$ ... $$`。** 列表项内用行内公式 `$...$`；必须用块级公式时，把它移出列表作为独立段落。
5. **行内公式 `$...$` 的 `$` 严格成对。** 末尾不要多写 `$` 变成 `$...$$`，否则多余 `$` 会破坏后续公式边界。
6. **长公式优先拆分。** 块级模式禁用自动换行，过宽会横向溢出；可拆成多个独立公式段，或拆成多个短行内公式。KaTeX 在行内模式下可在 `=`、`<`、`+`、`\times` 等外层运算符后自动断行。

### 打印材料补充规则

- 打印材料走 `study_kit.render_docx_print` 生成 DOCX，再转 PDF。该渲染器不解析 LaTeX 数学公式；正式打印材料优先使用普通文本、中文关系式和短式子，不要写需要公式渲染器才能读懂的 `$...$`。
- 打印源 Markdown 的标题只使用一至三级（`#`、`##`、`###`）。当前渲染器不解析四级及更深标题，`####` 会原样进入 PDF；进一步分组使用三级标题或加粗正文。
- 英文例句需要加粗时，直接用粗体包裹，不在粗体内部再嵌套行内代码，避免反引号原样输出到 PDF。
- 如需上下结构分数（包括数字分数如 `1/5`，代数分数如 `1/x`、`1/x^2`、`a/b`），在行内代码反引号中书写（如 `` `1/x` ``、`` `1/x^2` ``、`` `(x＋1/x)^2` ``），由 `study_kit.render_docx_print` 自动转换为原生 Word/OMML 上下式分数；数学校验器会拒绝行内代码外裸露的 `1/x` 或 `1/5` 等斜线分数，也不接受未经转换的 `$\frac{1}{x}$`。
- 指数一律用 LaTeX 上标语法 `^` 书写（不加 `$`）：单字符指数写 `x^2`、`3^a`，多字符指数必须加花括号，如 `2^{16}`、`3^{2a-b}`、`(2x-3)^{x+3}`、`(-1)^{2k}`；括号整体的幂写 `(-3x^2y)^3`。渲染器将其转换为原生 Word/OMML 上标（`m:sSup`）。数学材料禁止使用 `²`、`ᵃ`、`⁻` 等 Unicode 上标字符，校验器同时拒绝未加花括号的多位数字指数（如 `x^12`）。

### 支持的环境与扩展

- amsmath 环境：`matrix`、`pmatrix`、`bmatrix`、`array`、`cases`、`rcases`、`align`、`aligned`、`gather` 等可直接使用。
- mhchem 扩展：化学方程式可用 `\ce{2 H2 + O2 -> 2 H2O}`。
- `strict` 默认 `warn`：优先使用标准兼容写法。

## 图表（围栏代码块）

MarkText 识别四种图表围栏语言：`mermaid`、`flowchart`、`sequence`、`plantuml`。

````markdown
```mermaid
flowchart LR
  A[输入图像] --> B[提取特征]
  B --> C[渲染]
```
````

规则：

1. **节点文字保持纯文本短句**，不要含 LaTeX 反斜杠（`\sum`、`\alpha`、`\mathbf{x}`）。需要数学含义用中文或 ASCII 描述。
2. **节点文字不要嵌套未配对的括号、方括号或复杂引号。** 避免 `D["特征 [F_p]"]`，改成 `D[特征 F_p]`。
3. **复杂推导不塞进图节点。** 图只表达逻辑结构，公式用 Markdown 公式表达。
4. **Mermaid 11.x+ 兼容性规避规则**：
   - 避免在节点文本、连线标签、子图标题中包含希腊字母（如 `ε`、`θ`）、特殊数学符号（如 `√`、`~`、`>`、`<`）以及圆括号 `()` 和下划线 `_`。
   - 数学变量做纯 ASCII 扁平化（例如 `x_0` → `x0`、`x_t` → `xt`、`ε` → `eps`、`θ` → `theta`）。
   - 分支逻辑与比较运算符使用中文文本描述（例如 `|t > 1|` 写为 `|t 大于 1|`，`|t = 1|` 写为 `|t 等于 1|`）。

## 推荐写法速查

打印材料的 Markdown 表格由 `study_kit.render_docx_print` 渲染为原生 Word 表格：每行保留首尾竖线及相同列数，单元格内换行用 `<br>`，字面竖线写 `\|`。不要把表格行脱离表头和分隔行单独书写；普通数学短式子仍使用文本与 Unicode，不能假定表格支持 LaTeX。表内音标使用同一字体整串渲染，避免 PDF 提取时普通拉丁字母和 IPA 字符错序；打印前同时检查可见字形与提取文本。

LibreOffice 会合并两个直接相邻的 Word 表格，可能把前表表头重复到后表；渲染器会在独立表格之间插入极小的分隔段落。显式分页使用与后文保持同页的段前换页，避免单独的换页符段落恰逢自动分页时多出空白页。

列表内公式：

```markdown
- 更新均值：$\boldsymbol{\mu}_{t+1} = \boldsymbol{\mu}_t + \Delta \boldsymbol{\mu}$。
- 更新协方差：$\boldsymbol{\Sigma}_{t+1} = \boldsymbol{\Sigma}_t + \Delta \boldsymbol{\Sigma}$。
```

独立公式：

```markdown
体渲染权重定义为：

$$
w_i = T_i \left(1 - \exp(-\sigma_i \delta_i)\right)
$$

下一段正文从这里开始。
```

关系符示例：

```markdown
损失 $\mathcal{L} \coloneqq \sum_i w_i \lVert c_i - C_i \rVert^2$，当 $\sigma \to 0$ 时 $\mathcal{L} \implies 0$。
```
