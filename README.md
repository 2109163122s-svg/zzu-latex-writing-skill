# 写作13｜LaTeX 写作与编译 Skill (`weekly-skill-latex-writing`)

## 1. 适用范围与核心能力
本 Skill 面向科研论文的 **LaTeX 源码撰写、模板适配、编译排错与可重复构建闭环**，重点解决四个核心问题：
- **编译得通**：自动识别引擎（`pdflatex` / `xelatex` / `lualatex`）与文献后端（`bibtex` / `biber`），执行多轮收敛构建，并全量解析 `.log` / `.blg` 中**全部**报错（`file:line:category`）、`Reference/Citation undefined` 与 4 类 `Overfull \hbox`/`\vbox` 溢出。
- **改得对**：静态检查环境栈配对、`tabular`/`siunitx`/`tabularx`/`longtable` 列数与 `&` 数量、`label/ref` 与 `cite/.bib` 双向一致性、宏包冲突；通过 `diff_check` 核对改稿前后数值（含 `94.2\%` 等百分号）与引用集合不漂移，并作为 `finalize` 硬门禁。
- **交得可用**：输出可继续编辑的干净源码目录 `/app/output/latex_src/`、编译后 PDF、PNG 页面预览、`build_manifest.md` 与全契约 `result.json`。
- **复现得了**：在 `build_recipe` 与 `build_manifest.md` 中完整记录引擎版本、宏包列表、编译命令与轮次、产物 SHA256。

## 2. 环境与依赖
- **Python**：Python 3.8+（`scripts/latex_tool.py` 仅使用标准库，零第三方依赖）。
- **TeX 工具链**（由评测容器或本地 TeX Live 提供）：`pdflatex` / `xelatex` / `lualatex`、`bibtex` / `biber`、`kpsewhich`、`pdftoppm`（用于渲染 PNG 预览）。若部分工具缺失，脚本会自动检测并在报告中诚实标注。

## 3. 完整五步调用流程
```bash
# Step 1: 探测输入工程结构与契约字段
python3 scripts/latex_tool.py inspect --input-dir /input --out /app/work/case_brief.json
python3 scripts/latex_tool.py init --case /input/case.json --out /app/output/result.json

# Step 2: 在 /app/work/src 撰写或修改源码（不直接修改 /input）

# Step 3: 静态深度体检
python3 scripts/latex_tool.py lint --src-dir /app/work/src --engine auto --out /app/work/lint_report.json --strict

# Step 4: 多轮收敛编译与 PNG 预览生成
python3 scripts/latex_tool.py build --src-dir /app/work/src --engine auto --max-rounds 4 \
  --work-dir /app/work/build --out-dir /app/output --report /app/work/build_report.json

# Step 5: 数值/引用保真核验、装配与终版校验
python3 scripts/latex_tool.py diff_check --orig-dir /input --new-dir /app/work/src --out /app/work/diff_report.json
python3 scripts/latex_tool.py finalize --case /input/case.json --draft /app/work/draft.json \
  --lint /app/work/lint_report.json --build /app/work/build_report.json \
  --diff /app/work/diff_report.json --out /app/output/result.json
python3 scripts/latex_tool.py validate --case /input/case.json --result /app/output/result.json
```

## 4. 输入与输出说明
- **输入**：`/input/case.json`（含 `case_id`、`output_contract`）、`/input/task.md` 及待处理 `.tex`/`.bib`/`.cls`/`.sty`/图片/数据底稿（若仅含 `case.json` + `task.md` 且契约非空，支持从零起草）。
- **核心输出字段（`result.json`）**：
  - `case_id` / `status`（`success` | `partial` | `refused` | `failed`）/ `overall`（`pass` | `fail`）/ `status_reason`
  - `deliverables`：`editable_src_dir`（`latex_src`）、`compiled_pdf`、`preview_images`、`build_manifest`
  - `build_recipe`：`main_tex`、`engine`、`engine_version`、`bib_backend`、`packages`、`rounds_executed`、`commands_executed`、`pdf_sha256`
  - `diagnostics`：`lint_errors`、`compile_errors`、`undefined_references`、`undefined_citations`、`overfull_boxes`
  - `changes` / `source_mappings` / `missing_materials` / `uncertainty` / `manual_confirm_items`
- **最小调用示例**：见 [examples/minimal_project/](examples/minimal_project/) 与示意输出 [examples/result.example.json](examples/result.example.json)（非正式测试输出）。运行 `python3 scripts/latex_tool.py lint --src-dir examples/minimal_project --out lint.json` 可直接检出 `broken_table.tex` 中的列数错、悬空引用与悬空 `\cite`。

## 5. 目录结构
- `SKILL.md`：Agent 执行入口与工作流。
- `scripts/latex_tool.py`：确定性检查、多轮构建、日志解析、差异核验与契约装配工具。
- `scripts/selftest.py`：回归与对抗测试套件（10 个测试套件）。
- `references/error_catalog.md`：常见 LaTeX 编译错误根因速查表（13 类）。
- `references/ab_evidence.md`：同工程基线 Agent vs Skill Agent 公平对照实验记录。
- `examples/minimal_project/` & `examples/result.example.json`：最小可复现工程与示意输出。
- `environment/resources.yaml`：运行时资源声明。

## 6. 限制与维护
- **限制**：复杂自定义宏内部展开的表格列数仍以真实 TeX 编译结果为准；缺少私有 `.cls` 或商业字体时，本 Skill 诚实标记 `partial` 并登记缺失项，不伪造编译。
- **维护**：ZZU Science Agent Team · 版本 `1.1.0` · 自测命令：`python3 -B scripts/selftest.py`。
