# 检查与交付

## 工具和文件

命令行使用 Python 3.10+。CSV 和 TSV 概览仅需标准库。绘图使用 Matplotlib 3.8+ 与 NumPy。按需使用 openpyxl 读取 XLSX、python-pptx 输出 PPTX、PyMuPDF 1.24.3+ 检查 PDF、Pillow 检查位图。缺少依赖时优先复用已有环境，必要时在项目虚拟环境中安装所需包。只有项目确实要用的部分才需要安装。

```bash
python3 "$SKILL/scripts/figure.py" draw fig.json --out figures/fig1 --formats pdf svg png
python3 "$SKILL/scripts/figure.py" check figures/fig1.pdf --width-mm 89 --min-pt 6
python3 "$SKILL/scripts/figure.py" check figures/fig1.png --width-mm 89 --min-dpi 300
python3 "$SKILL/scripts/figure.py" check method.pptx method.drawio
```

- 图稿公用字段为 `width_mm`、`height_mm`、`font_pt`、`font`、`dpi` 和 `formats`。`font` 使用已安装字体家族的名字。模板文字按字面排版，含 TeX 公式的图使用定制脚本。只指定 JSON 时结果放在它旁边。`--out` 覆盖输出前缀，`--formats` 覆盖格式列表。
- 支持 `pdf`、`svg`、`png`、`tiff`。方法图另支持 `pptx` 和 `drawio`。默认数据图输出前三种，方法图还输出 draw.io。`.qa.json` 保存输入摘要、数据行数或图结构、检查结果及警告。配置与表格应留在项目中，供后续复画。再次导出同名文件时，先识别已有手工改动。`--force` 只更换此次选中的输出和报告，其他旧格式需分清版本。
- 检查不会改文件。`check` 发现尺寸超出 0.15 mm 容差或低于指定阈值时退出码为 2。`--strict` 还将无法验证等警告计入失败。缺少测量工具时换用 `pdfinfo`、`pdffonts` 等核实。不要把没有检查当成检查通过。

## 中文与 PDF 字体

从图中复制一行中英文混排文字检查，再看 `pdffonts` 输出。若 OpenType/CFF 被声明成 TrueType，优先换成覆盖所需字符的 TrueType 字体。也可在 JSON 设置 `"pdf_backend":"cairo"`，并用 `"font":"Noto Sans CJK SC"` 等已安装的单个字体覆盖全图。此选项需要系统 Cairo 和 cairocffi 或 pycairo。复核中英文、负号与字间距。分组柱图的纹理在 Cairo 中可能丢失，保留默认 PDF 后端。编辑 SVG 或 PPTX 的设备也需要对应字体。

## 图稿验收

1. **核对内容。** 对照输入检查最大值、最小值、不同组的若干观测、样本数、单位、误差定义和范围。确认视觉编码与图注对应。特别核对不占优的结果、失败及分母。图中的比率是否使用相同基数，零值、缺失和未测是否可区分。
2. **核对尺寸。** 先看目标模板的栏宽与最终缩放比例。未指定时可用 89 mm 单栏或 178 mm 跨栏、8 pt 基准字、300 dpi 预览起步。这些是示例，投稿要求优先。固定尺寸时同时禁用自动裁边和保存时的紧边框。PDF 页宽等于点数乘 25.4 再除以 72。以期望宽度保存了画布，仍要量成品。位图的有效 DPI 取横向像素数乘 25.4 再除以实际排版宽度。
3. **渲染后检查。** 看最终 PDF 或导出图，按版面实际比例复核标注、图例、面板边界、箭头、零线、重合点和灰度辨识度。PDF 检查器测首页文字与字体，SVG 检查画布、文本节点和图像元素，位图检查像素与分辨率。PPTX 与未压缩 draw.io 检查内部对象及连线端点。这些检查不能判断图意、所有遮挡、跨应用字体替换或期刊是否接受。
4. **交还作者。** 交付需要的成品与可复现入口，说明必要的输入、命令和已知限制。若要配合论文，图注使用可独立阅读的短句，交代比较对象、样本单位、各面板职责、误差和符号含义。模拟图明确标示，避免让示例数字进入正式稿件。
