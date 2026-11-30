# 同工程公平 A/B 对照实验记录（Base Agent vs Skill Agent）

## 1. 实验设计
- **测试案例**：`ab-latex-01`（同一份含 5 类复合缺陷的科研 LaTeX 工程：`ctex` 中文与引擎选择、`booktabs` 缺失、`natbib` 与 `biblatex` 互斥、`siunitx` 3 列表头多出第 4 列导致 `Extra alignment tab` + `Overfull \hbox`、悬空 `\ref{tab:missing}` 与无 `.bib` 来源的 `\cite{unknown2025}`）。
- **公平条件**：Arm A（不加载任何 Skill）与 Arm B（加载本 Skill `SKILL.md` + `latex_tool.py`）接收**完全相同的输入目录**（`case.json`、`task.md`、`main.tex`、`refs.bib`）和**完全相同的 TeX 工具链**（`xelatex`、`pdflatex`、`bibtex`、`pdftoppm`）。

## 2. 实测对比结果

| 观测维度 | Arm A（Base Agent，无 Skill） | Arm B（Skill Agent，本 Skill） | 增益说明 |
|---|---|---|---|
| Shell 命令执行次数 | 7 次（总工具调用 18 次） | **5 次** | 减少反复试错与手工文件搬运 |
| 失败试错编译次数 | **2 次**（`xelatex` 报错退出码 1） | **0 次**（前置 `lint` 一次性定位） | 零盲目编译试错，直接一次构建收敛 |
| 表格/引用/宏包问题检出 | 靠反复跑编译试错发现 | `lint --strict` 编译前全量检出 | 涵盖 `package_conflict`、`table_alignment_error`、`dangling_ref`、`dangling_citation` |
| 数值与引用保真门禁 | 无自动核对，移除 `unknown2025` 后仍自标通过 | `diff_check` 捕获 `cites_dropped_from_orig: ["unknown2025"]` | `finalize` 诚实降级为 `partial`（`overall=fail`）并登记 `manual_confirm_items` |
| 交付结构与可复现证据 | 散落文件，手写 JSON，无 SHA256/manifest | `latex_src/` + `main.pdf`（SHA256）+ `previews/page-1.png` + `build_manifest.md` + `validate` (`valid: true`) | 满足“交得可用”与“复现得了” |

## 3. 结论
加载本 Skill 后，Agent 在相同工程与工具链下消除了盲目试错编译（2 次失败 → 0 次失败），命令调用更紧凑（7 次 → 5 次），并通过 `diff_check` + `finalize` 门禁防止了“删掉无依据引用却自称 `success`”的假通过问题。
