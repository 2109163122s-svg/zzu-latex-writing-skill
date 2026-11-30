# 本地模拟对照实验与设计预期（注：非平台固定案例）

> **诚实说明**：正式评测的 3 个固定案例与基础 Agent / Skill Agent 公平对照由平台统一运行；本文件仅记录我们在**本地沙箱（含动态模拟 TeX 工具链）**中对合成缺陷工程 `ab-latex-01` 进行的验证对比与设计预期，不冒充平台正式案例结果。

## 1. 本地验证工程设置
- **合成工程**：`ab-latex-01`（含 5 类缺陷：`ctex` 中文与引擎选择、`booktabs` 缺失、`natbib` 与 `biblatex` 互斥、`siunitx` 3 列表头多出第 4 列导致 `Extra alignment tab` + `Overfull \hbox`、悬空 `\ref{tab:missing}` 与无 `.bib` 来源的 `\cite{unknown2025}`）。
- **对照条件**：在本地相同输入文件与相同模拟 TeX 工具链（`xelatex`、`pdflatex`、`bibtex`、`pdftoppm`）下分别运行无 Skill 基线流程与本 Skill 五步流程。

## 2. 本地模拟对比观测与设计预期

| 观测维度 | 无 Skill 基线流程 | 加载本 Skill 流程 | 预期机制增益 |
|---|---|---|---|
| 盲目编译试错 | 需先运行编译报错再逐轮定位 | 先经 `lint --strict` 静态一次性全量定位 | 减少无谓编译试错轮次 |
| 表格/引用/宏包检出 | 依赖逐轮编译日志暴露 | 编译前检出 `package_conflict`、`table_alignment_error`、`dangling_ref`、`dangling_citation` | 在进入编译前阻断结构性错误 |
| 数值与引用保真门禁 | 移除无依据引用后仍易自标通过 | `diff_check` + `finalize` 门禁捕获丢失项并诚实降级为 `partial`（支持 `intentional_rewrites` 白名单） | 防止“静默删数/删引用却报 success” |
| 交付完整性与复现 | 手写结构易漏 SHA256 或构建命令记录 | 自动输出 `latex_src/` + `.pdf` + PNG 预览 + `build_manifest.md` + `validate` 校验 | 保证源码可编辑且构建可复现 |
