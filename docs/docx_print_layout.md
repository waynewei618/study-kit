# 共用 DOCX 打印版式

本文记录 `study_kit.render_docx_print` 的固定技术排版参数与标记语法。业务流程、题量约定、命名规范及人工验收规则由上层调用方自行维护。

## 固定版式

- 默认 A4 纵向，宽 `21.0 cm`、高 `29.7 cm`。需要横放的宽表可在该段内容前单列 `<!-- page-orientation: landscape -->`，恢复纵向用 `<!-- page-orientation: portrait -->`。开篇横放时把标记放在一级标题前，纸张方向发生变化时另起一页。
- 页边距：上 `1.70 cm`、下 `1.50 cm`、左/右 `1.70 cm`。
- 页眉、页脚距离均为 `1.27 cm`。
- 正文使用宋体五号，即 `10.5 pt`，行距 `1.2` 倍，段前/段后 `0 pt`。
- 正文中的题号和题干左缩进为 `0 cm`；字母选项每项一段，统一左缩进 `0.84 cm`。题干换行仍从正文左缘起，选项换行沿用选项左缘；普通有序列表使用自身列表缩进。
- 成对斜线内的国际音标整串使用 `DejaVu Sans`，字号不变，避免混合字体导致字符提取错序；中文正文仍用宋体。
- 页脚为 `<PDF 文件名> | 第 x 页 / 共 y 页`，每页居中、宋体，最大 `8 pt`；页数由 Word 字段生成，DOCX 转 PDF 后核对每页的实值。

## 渲染能力

`study_kit.render_docx_print` 支持一至三级标题、正文、列表、勾选项、引用块、粗体、行内代码、Markdown 表格、`---` 分页线和 `<!-- answer-space: N -->` 留白指令。行内代码中的数字或简单代数斜线分数（如 `1/5`、`1/x^2`、`a/b`）会转成原生 Word 上下式分数，`^` 指数写法转成原生 Word 上标。四级及更深标题会作为普通正文显示井号；需要进一步分组时使用三级标题或加粗正文。留白为无边框段落，N 为 1—4；复杂题需要更多空间时可以连续使用留白指令。

表格每行使用首尾竖线与相同列数，竖线字面量写作 `\|`，单元格内用 `<br>` 换行。表格作答点用于单行短词或符号填空，每个单元格最多一个 `[Qxx]`。整句和多步作答使用正文留白。表宽取所在节的正文宽，纵向为 `17.6 cm`，横向为 `26.3 cm`。列宽按内容长度分配，表头浅灰底、跨页重复，细灰边框，数据行不跨页拆分，表内仍为宋体五号、1.2 倍行距。空表头不生成表头行，并显式关闭首行重复。校验器逐节检查表宽，逐页检查 PDF 的 A4 尺寸，并核对横纵顺序、题答配对及并排内容。

连线表格前单独写 `<!-- matching-table -->`：该表关闭全部边框和可见小题序号，内部题答编号保留；各段使用距单元格文字起点 `2.0 cm` 的固定制表位。上下行均写“文字＋实际制表符＋○”，用 `<br><br>` 留出连线空间，使上下圆圈竖直对齐。此标记只作用于紧随其后的表格，后续普通题照常编号。

单份材料明确要求不显示小题序号时，在源文件中单独写 `<!-- unnumbered-questions -->`。正文与表格中的作答点均不添加“1.”等序号，内部 `[Qxx]` 及题答、可见内容校验仍保留；按栏目和位置核对答案。未写此标记的材料沿用原有编号方式。

单份复习材料需要显著分块时，可在源文件中单独写 `<!-- study-blocks -->`：二级标题 `14 pt`、灰底，三级标题 `11.5 pt`、浅灰底及黑色左边线，段前 `12 pt`、段后 `6 pt`；正文仍为宋体 `10.5 pt`、1.2 倍行距，段后改为 `3 pt`。该标记不显示在成品中，仅作用于显式标注的材料，不改变其他材料的默认版式。所有材料默认自然连续排版，仅在明显必要情形下手动分页。

构建器通过 `PrintLayoutConfig.profiles` 根据 `material_type` 选择排版 profile。`DEFAULT_MATERIAL_PROFILES` 中 `english` 和 `geography` 使用 `english` profile，其余使用 `standard`。两种 profile 默认共享 A4、字体和行距等基本约束。

可以在 `PrintLayoutConfig.profile_fonts` 中按 profile 名配置 `DocxFontConfig`，也可以为新 profile 配置字体并继承 `standard` 的段落和列表设置。字体及字号用于正文、列表和表格，标题字号随正文字号等量调整。页脚保持 `8 pt`，音标、拼音及特殊字形沿用各自的字体规则。直接调用 `render_markdown()` 和 `check_docx()` 时，两者可通过 `font=` 使用同一个配置。

```python
from study_kit import DocxFontConfig, PrintLayoutConfig

layout = PrintLayoutConfig(
    profiles={"general": "large"},
    profile_fonts={"large": DocxFontConfig(name="Noto Serif CJK SC", size_pt=16)},
)
```

数学表达按 [Markdown 公式规范](markdown_formula_guide.md) 使用现有渲染器支持的行内分数与 `^` 指数写法；其他复杂公式先确认渲染支持，再用临时样例验证。

## 模块职责

源文件中可选的单独一行 `<!-- material-tier: ... -->` 注释会被渲染器忽略，供上层调用方自行声明材料档位并结合校验钩子检查。

- `study_kit.print_validation_common`：共用的标题、题号解析与 Poppler PDF 提取函数。
- `study_kit.validate_print_material`：通用题答、DOCX 和 PDF 契约校验；调用方可通过 `extra_checker` 注入业务级校验，通过 `ignored_terms` 配置空白页检测时忽略的页眉词。
- `study_kit.build_print_material`：先在临时目录渲染 DOCX、转换 PDF，再执行校验；调用 `publish()` 成组原子替换正式产物，替换失败时恢复旧文件。

### 拼音与注音排版

显式注音标记 `<ruby>乌鸦<rt>wū yā</rt></ruby>` 生成逐字原生 Word 注音；`<pinyin>乌鸦<rt>wū yā</rt></pinyin>` 生成同行 `wū yā（乌鸦）`。汉字 `16 pt`、拼音 `12 pt`，拼音使用 `DejaVu Sans`；纯拼音练习可用 `<phonetics>ā　á　ǎ　à</phonetics>`，英语字母与字音材料也可用 `<phonetics>c　a　t</phonetics>`，字号 `16 pt`、`DejaVu Sans`。PDF 题目校验比对标记内的可见文字，仍检查题号与实际内容。注音由源文指定，渲染器不猜测读音；汉字与注音数量不一致或标签损坏时拒绝构建。

`<!-- keep-together:start -->` 与 `<!-- keep-together:end -->` 将小组词表、长词和口头检查连成连续块，避免表格末尾与检查分到两页。块不能嵌套，内容应小于一页。最终是否同页仍须检查 PDF。普通正文与非拼音材料保持现有字号和行距。

看词写拼音使用 `<han>妈妈</han>` 显示 `16 pt` 汉字、不显示读音或可见序号。单元格写为 `<!-- answer-space: 1 --><br>[Qxx] <han>妈妈</han>`，在汉字正上方留 `24 pt`（约 `8.5 mm`）高度的空白；表头各格留空时不渲染表头行。内部 `[Qxx]` 仍逐项配对答案，不占用口头检查的可见题号，答案独立放在核对文件。

拼音词表及注音练习表采用等宽列；三列表格段前后各 `3 pt`、1.2 倍行距，密集四列及练习五列各 `1 pt`、单倍行距，汉字与注音字号不变。明确要求按指定原稿逐面对应制作双面材料时，每面标题包含 `（原稿第2页·正面）` 或 `（原稿第2页·背面）`；校验器据此检查原页连续正反配对、总面数，以及标题、注音内容和检查题所在面。

### 生僻字子集

遇到 Unicode `U+2E26B` 时，渲染器显式使用包内字体家族 `StudyKit Rare Han`（`src/study_kit/fonts/RareHan.ttf`）。`study_kit.build_print_material.libreoffice_environment()` 通过 `importlib.resources` 读取该字体并生成临时 `fonts.conf`，确保 LibreOffice headless 转换能找到对应字形。
