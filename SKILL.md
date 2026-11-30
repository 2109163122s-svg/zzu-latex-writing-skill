---
name: weekly-skill
description: Evidence-grounded LaTeX writing, static linting, multi-round reproducible compilation, and source-preserving verification skill. Diagnoses all file:line errors and Overfull hboxes instead of stopping at the first error, enforces tabular/citation/label/package consistency, renders PDF/PNG previews, and delivers clean editable TeX sources with reproducible build recipes and full-contract result.json.
---

# 写作13｜LaTeX 写作与编译（Reproducible & Source-Preserving LaTeX）

本 Skill 用于完成科研论文的 **LaTeX 写作、模板适配、编译排错与可重复构建**，确保**编译得通、改得对、交得可用、复现得了**。

## 核心铁律

1. **编译得通（全量诊断而非盲修）**：运行多轮编译并解析 `.log`/`.blg` 中**全部**报错、`Reference/Citation undefined` 与 `Overfull \hbox`（精确到 `file:line:category`），参考 `references/error_catalog.md` 对症修复；禁止靠删除报错段落或用 `\resizebox{\textwidth}{!}` 硬缩宽表掩盖排版问题。
2. **改得对（事实与引用保真）**：写作或改稿前后运行 `diff_check` 核对数值（小数、百分比、科学计数法）与 `\cite{}` 集合，确保公式、表格、参考文献与原文意图及模板要求一致。
3. **交得可用（交付完整源码 + 预览）**：始终在 `/app/output/latex_src/` 保留可继续编辑的完整 `.tex`/`.bib`/模板源码，同时交付编译生成的 `.pdf`、`/app/output/previews/page-*.png` 预览图及 `/app/output/build_manifest.md`。
4. **复现得了（记录环境与轮次）**：完整记录 TeX 引擎、版本、宏包列表、实际执行命令序列、编译轮次与产物 SHA256。
5. **诚实边界**：若系统缺少特定 `.cls`/`.sty`、字体或输入材料不足，**禁止编造**；如实记录到 `missing_materials[]` / `uncertainty[]`，编译未通过时绝不标记为 `success`。

## 路径定位（64 请求 / 900 秒预算）

```bash
SKILL_DIR="/skills/weekly-skill"
[ -f "$SKILL_DIR/scripts/latex_tool.py" ] || SKILL_DIR="$(cd "$(dirname "$(find /skills /app -maxdepth 4 -name 'latex_tool.py' 2>/dev/null | head -n 1)")/.." && pwd)"
mkdir -p /app/work/src /app/work/build /app/output
```

## 五步执行流程

### Step 1：探测 `/input` 工程结构与工具链
```bash
python3 "$SKILL_DIR/scripts/latex_tool.py" inspect --input-dir /input --out /app/work/case_brief.json
python3 "$SKILL_DIR/scripts/latex_tool.py" init --case /input/case.json --out /app/output/result.json
```
核对 `case_brief.json` 中的 `contract_keys`、`main_tex_candidates`、`recommended_engine`（含 `ctex`/`xeCJK`/`fontspec` 或中文字符自动推荐 `xelatex`）、`recommended_bib_backend`、`missing_packages_detected` 与 `/input/task.md` 的具体要求。

### Step 2：在 `/app/work/src/` 准备或撰写/修改 LaTeX 源码
将 `/input` 中的源码与资源复制到 `/app/work/src/`（跳过 `case.json` 与 `task.md`）后再进行写作、模板迁移或修改，绝不直接覆盖 `/input`。

### Step 3：静态体检（`lint`）
```bash
python3 "$SKILL_DIR/scripts/latex_tool.py" lint \
  --src-dir /app/work/src \
  --engine auto \
  --out /app/work/lint_report.json \
  --strict
```
硬错误（`rc=1`）：`environment_mismatch`（未闭合/错位环境）、`table_alignment_error`（表格 `&` 列数超标）、`dangling_ref`（悬空 `\ref`/`\eqref`）、`dangling_citation`（`.bib` 中不存在的 `\cite`）、`package_conflict`（如 `natbib` 与 `biblatex` 混用）、`engine_mismatch`。必须修复后再编译。

### Step 4：多轮可重复编译与预览渲染（`build`）
```bash
python3 "$SKILL_DIR/scripts/latex_tool.py" build \
  --src-dir /app/work/src \
  --engine auto \
  --max-rounds 4 \
  --work-dir /app/work/build \
  --out-dir /app/output \
  --report /app/work/build_report.json
```
- 脚本自动执行 `engine -> bibtex/biber (按需) -> engine ...` 直到 `.aux` 收敛。
- 若 `rc=1`：查看 `/app/work/build_report.json` 中的 `diagnostics.errors`、`undefined_references`、`undefined_citations`、`overfull_boxes`，结合 `references/error_catalog.md` 修复后重跑 Step 3–4。
- 编译通过后检查 `/app/output/previews/page-*.png`（如存在 `pdftoppm`）确认无明显溢出版面。

### Step 5：数据保真核验（`diff_check`）、装配与终审
```bash
python3 "$SKILL_DIR/scripts/latex_tool.py" diff_check \
  --orig-dir /input --new-dir /app/work/src --out /app/work/diff_report.json
```
整理 `/app/work/draft.json`（含 `changes[]`、`source_mappings[]`、`missing_materials[]`、`uncertainty[]`、`manual_confirm_items[]` 及 `case.json` 要求的其他 `output_contract` 字段），执行装配与校验：
```bash
python3 "$SKILL_DIR/scripts/latex_tool.py" finalize \
  --case /input/case.json \
  --draft /app/work/draft.json \
  --lint /app/work/lint_report.json \
  --build /app/work/build_report.json \
  --diff /app/work/diff_report.json \
  --out /app/output/result.json
python3 "$SKILL_DIR/scripts/latex_tool.py" validate \
  --case /input/case.json --result /app/output/result.json
```

## 异常处置（Failure Modes）
- **真正空输入（`inspect` 返回 `rc=2` 即 `status == "empty_input"` 且 `contract_keys` 为空）**：运行 `latex_tool.py finalize --case /input/case.json --status refused --reason "<原因>" --out /app/output/result.json`。若 `/input` 仅含 `case.json` 与 `task.md` 但 `contract_keys` 非空（例如从零写作或模板迁移任务），`inspect` 会返回 `rc=0`，此时应直接按 `task.md` 与 `case.json` 在 `/app/work/src/` 起草源码并完成后续流程，**禁止误判 `refused`**。
- **数值/引用漂移**：`diff_check` 发现 `numbers_dropped_from_orig` 或 `cites_dropped_from_orig` 非空时，`finalize` 会自动将 `status` 降级为 `partial`、`overall=fail`；必须核对并补回丢失的数值（含 `94.2\%` 百分号）或引用后重跑 `diff_check` 与 `finalize`。若为**已核对的等价改写**（如 `94.2\%` → `\SI{94.2}{\percent}`、`128` → `1.28\times10^{2}`），在 `draft.json` 的 `intentional_rewrites[]` 中逐条列出原值即可豁免；该列表会原样写入 `result.json` 供复核。**仅用于等价改写，不得用于掩盖真实丢失。**
- **缺系统宏包/字体/TeX 引擎**：在 `draft.json` 的 `missing_materials[]` 与 `uncertainty[]` 中明确写明缺失文件名与排查命令输出，走 `finalize` 输出 `partial` 结果，严禁虚构编译通过。
