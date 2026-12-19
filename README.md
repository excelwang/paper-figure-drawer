# Paper Figure Drawer

用 Codex 从实验数据绘制统计图，从方法描述制作可编辑的流程图和架构图。支持中英文标注、按栏宽导出、检查成品尺寸与连线，并保留复画所需的配置和代码。

![示意图展示如何用全表扫描和倒排索引查找同一个键，两条路径都返回记录 2 和 6](assets/lookup.svg)

上图用相同输入解释两种查询路径。要比较实际耗时，还需要测量数据。

## 安装与调用

把仓库克隆到 Codex 的技能目录。已有同名技能时，请先保留本地修改。

```bash
git clone https://github.com/excelwang/paper-figure-drawer.git \
  "${CODEX_HOME:-$HOME/.codex}/skills/paper-figure-drawer"
```

在 Codex 中可以直接提出绘图要求。

> 用 `$paper-figure-drawer` 按 trace 配对比较两种方法的耗时，标出变慢的样本。按 89 mm 单栏宽度交付 PDF、PNG 和复画文件。

> 用 `$paper-figure-drawer` 把方法章节中的处理流程画成可编辑的 PPTX。核对箭头方向，说明哪些步骤只在离线阶段运行。

也可以配合 [paper-writer](https://github.com/excelwang/paper-writer) 写论文，或配合 [academic-ppt-imagegen](https://github.com/excelwang/academic-ppt-imagegen) 制作汇报。

## 运行本地示例

在仓库根目录使用 Python 3.10 或更新版本。以下命令适用于 Bash，示例数据均为模拟数据。

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

```bash
python3 scripts/figure.py profile assets/paired.csv --key trace method
python3 scripts/figure.py draw assets/paired.json --out example-output/paired
python3 scripts/figure.py draw assets/method.json --out example-output/method
python3 scripts/figure.py check example-output/paired.pdf --width-mm 89 --strict
python3 scripts/figure.py check example-output/method.pptx example-output/method.drawio --strict
```

打开 `example-output/` 查看配对图、方法图和对应的 `.qa.json` 报告。方法图另有可编辑的 PPTX 和 draw.io 文件。再次运行时可更换输出前缀，确认可以覆盖已有导出后再给 `draw` 加上 `--force`。

## 文档

- [技能说明](SKILL.md) 介绍如何规划、制作和审阅图稿。
- [数据图与多面板](references/data.md) 说明 CSV、TSV、XLSX 和 JSON 配置。
- [方法图与可编辑交付](references/diagrams.md) 说明节点、连线和分支布局。
- [检查与交付](references/quality.md) 说明中文字体、可选 Cairo 后端、图稿尺寸与人工核对步骤。
