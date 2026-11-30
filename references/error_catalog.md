# LaTeX 编译错误与排版问题根因速查表

> 供 Agent 在 `latex_tool.py lint` 与 `latex_tool.py build` 定位报错后快速修复，避免盲目删改或只修第一条报错。

| 报错特征 / 日志关键词 | 根因分类 | 典型原因与精准修复动作 |
|---|---|---|
| `! Undefined control sequence.` | `undefined_control_sequence` | 1) 拼写错误或漏写 `\usepackage{...}`（如 `\toprule` 缺 `booktabs`、`\mathbb` 缺 `amssymb`、`\includegraphics` 缺 `graphicx`、`\text` 缺 `amsmath`）；2) 自定义宏未定义或作用域错误。 |
| `! LaTeX Error: File '... .sty/.cls' not found.` | `missing_package_or_cls` | 1) 模板 `.cls`/`.sty` 未随源码放在工作目录；2) 用 `kpsewhich` 确认发行版是否安装。若确实缺失，登记到 `missing_materials[]`，禁止伪造编译通过。 |
| `! Package fontspec Error:` / `Fatal fontspec error` | `engine_mismatch_or_missing_font` | `fontspec` / `xeCJK` / `ctex` 必须在 `xelatex` 或 `lualatex` 下编译，不能用 `pdflatex`；若是系统缺字体，用 `fc-list` 查可用替代字体或登记 `missing_materials[]`。 |
| `! Missing $ inserted.` / `! Extra }, or forgotten $.` | `math_mode_error` | 1) 正文中未转义 `_`、`^`、`&`、`%`、`#`；2) 数学环境未闭合或公式内误用纯文本命令。 |
| `! Extra alignment tab has been changed to \cr.` | `table_alignment_error` | `tabular` / `longtable` / `tabularx` 某行的 `&` 数量多于列定义数，或表头 `\multicolumn` 跨列数与实际列数不匹配。 |
| `! LaTeX Error: \begin{...} on input line X ended by \end{...}.` | `environment_mismatch` | 环境嵌套错位或遗漏 `\end{...}`，用 `latex_tool.py lint` 直接定位未闭合栈顶行号。 |
| `LaTeX Warning: Reference '...' undefined` / `There were undefined references.` | `undefined_reference` | 1) 编译轮次不足（需至少 2 轮 `engine` 写入 `.aux`）；2) `\ref{key}` 与 `\label{key}` 拼写不一致或漏写 `\label`。 |
| `LaTeX Warning: Citation '...' undefined` / `I found no \bibdata` | `undefined_citation` | 1) 未执行 `bibtex` / `biber` 或未再跑 2 轮 `engine`；2) `.bib` 缺少对应 key，或 `\bibliography{}` 路径不对。 |
| `Overfull \hbox (...pt too wide)` / `Overfull \vbox` | `overfull_hbox` / `overfull_vbox` | 1) 宽表或长公式超出版心（常见于 `in paragraph`、`detected at line`、`in alignment`）：优先使用 `tabularx`/`p{...}`/拆分公式（`multline`/`split`/`align`），**不要用 `\resizebox{\textwidth}{!}` 硬缩字号掩盖**；2) 长 URL/代码用 `\url{}` 或 `\seqsplit{}`。 |
| `Package hyperref Warning:` / `Option clash for package ...` | `package_conflict_or_order` | 1) 同一宏包被不同选项重复加载；2) `hyperref` 一般应放在导言区末尾（`cleveref` 例外，需在 `hyperref` 之后）；3) `natbib` 与 `biblatex` 互斥，不可同时加载。 |
| `! Package siunitx Error:` / `S` 列文本未加花括号 | `siunitx_S_column_error` | `siunitx` 的 `S[table-format=...]` 列内若出现非数字表头或文本（如 `Method`、`--`），必须用 `{Method}` 花括号包裹，否则被当数字解析报错。 |
| `tabularx` `X` 列未换行 / `File ended while scanning use of \TX@get@body` | `tabularx_error` | 1) `tabularx` 内部不可嵌套未保护的 `\\` 或缺失 `\end{tabularx}`；2) 至少需包含一个 `X` 列且总宽度常设为 `\textwidth`。 |
| `longtable` 跨页表头重复/列宽抖动 | `longtable_pagination_error` | 1) `longtable` 需用 `\endfirsthead`、`\endhead`、`\endfoot`、`\endlastfoot` 分段；2) 列宽写进 `.aux`，需至少编译 **2–3 轮** 才能收敛对齐。 |
