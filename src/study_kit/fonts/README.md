# 打印材料生僻字字体

`RareHan.ttf` 是从 BabelStone Han 16.0.3 生成的最小字体子集，只保留 Unicode `U+2E26B`（简体“纟+委”字），用于在需要时以教材字形输出到 PDF。

- 原字体：https://www.babelstone.co.uk/Fonts/Han.html
- 修改内容：仅保留 `U+2E26B`，并将字体家族名设为 `StudyKit Rare Han`（PostScript 名 `StudyKitRareHan-Regular`）
- 许可证：同目录 `ARPHIC_PUBLIC_LICENSE.txt`

该子集不替代正文宋体；渲染器只在遇到 `U+2E26B` 时使用它，并在 LibreOffice 渲染阶段通过 `importlib.resources` 动态导出到临时 fontconfig 配置。
