#!/usr/bin/env python3
"""Comprehensive regression and adversarial test suite for latex_tool.py."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent / "latex_tool.py"
sys.path.insert(0, str(TOOL.parent))
import latex_tool  # noqa: E402


def run_cli(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(TOOL), *args],
        capture_output=True,
        text=True,
        env=env,
        encoding="utf-8",
        errors="replace",
    )


def test_1_inspect_and_empty_input() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        inp = root / "input"
        inp.mkdir()
        # Truly empty input (no contract_keys, no source files) -> rc=2
        (inp / "case.json").write_text(json.dumps({"case_id": "c-00"}), encoding="utf-8")
        (inp / "task.md").write_text("# Task", encoding="utf-8")
        r_empty = run_cli("inspect", "--input-dir", str(inp), "--out", str(root / "empty.json"))
        assert r_empty.returncode == 2, f"Expected rc=2 for truly empty input, got {r_empty.returncode}"

        # Contract-only input (write-from-scratch) -> rc=0
        (inp / "case.json").write_text(json.dumps({
            "case_id": "c-01",
            "output_contract": {"fields": {"deliverables": "dict", "build_recipe": "dict", "summary": "str"}},
        }), encoding="utf-8")
        r_contract_only = run_cli("inspect", "--input-dir", str(inp), "--out", str(root / "contract_only.json"))
        assert r_contract_only.returncode == 0, f"Expected rc=0 for contract-only input, got {r_contract_only.returncode}"

        # Add CJK main.tex + refs.bib
        (inp / "main.tex").write_text(
            "\\documentclass{article}\n\\usepackage{ctex}\n\\begin{document}\n中文测试 \\cite{k1}\n\\bibliography{refs}\n\\end{document}\n",
            encoding="utf-8",
        )
        (inp / "refs.bib").write_text("@article{k1, title={Test}, year={2025}}\n", encoding="utf-8")

        r_ok = run_cli("inspect", "--input-dir", str(inp), "--out", str(root / "brief.json"))
        assert r_ok.returncode == 0, r_ok.stderr
        brief = json.loads((root / "brief.json").read_text(encoding="utf-8"))
        assert brief["recommended_engine"] == "xelatex"
        assert brief["recommended_bib_backend"] == "bibtex"
        assert "summary" in brief["contract_keys"]
        assert brief["case_id"] == "c-01"


def test_2_lint_clean_and_valid_tabular() -> None:
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "src"
        src.mkdir()
        (src / "refs.bib").write_text("@inproceedings{smith2024, title={Fast}, year={2024}}\n", encoding="utf-8")
        (src / "main.tex").write_text(
            "\\documentclass{article}\n"
            "\\usepackage{amsmath,booktabs}\n"
            "\\usepackage{hyperref}\n"
            "\\usepackage{cleveref}\n"
            "\\begin{document}\n"
            "See Table~\\ref{tab:res} and \\cite{smith2024}.\n"
            "\\begin{table}[ht]\n"
            "\\begin{tabular}{l*{2}{c}}\n"
            "\\toprule\n"
            "Method & Acc & F1 \\\\\n"
            "\\midrule\n"
            "\\multicolumn{3}{c}{Summary} \\\\\n"
            "Ours & 94.2 & 93.8 \\\\\n"
            "\\bottomrule\n"
            "\\end{tabular}\n"
            "\\label{tab:res}\n"
            "\\end{table}\n"
            "\\end{document}\n",
            encoding="utf-8",
        )
        out = Path(td) / "lint.json"
        r = run_cli("lint", "--src-dir", str(src), "--engine", "pdflatex", "--out", str(out), "--strict")
        assert r.returncode == 0, out.read_text(encoding="utf-8")
        rep = json.loads(out.read_text(encoding="utf-8"))
        assert rep["errors"] == []
        assert rep["warnings"] == []


def test_3_lint_catches_all_adversarial_errors() -> None:
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "src"
        src.mkdir()
        (src / "refs.bib").write_text(
            "@article{a1, title={One}}\n@article{a1, title={Dup}}\n",
            encoding="utf-8",
        )
        (src / "main.tex").write_text(
            "\\documentclass{article}\n"
            "\\usepackage{natbib}\n"
            "\\usepackage{biblatex}\n"
            "\\usepackage{hyperref}\n"
            "\\usepackage{booktabs}\n"
            "\\begin{document}\n"
            "% TODO comment should still warn\n"
            "Ref \\ref{missing_lbl} and \\cite{missing_bib}.\n"
            "\\begin{tabular}{lc}\n"
            "A & B & C \\\\\n"
            "\\end{tabular}\n"
            "\\begin{equation}\n"
            "x = 1\n"
            "\\end{document}\n",
            encoding="utf-8",
        )
        out = Path(td) / "lint.json"
        r = run_cli("lint", "--src-dir", str(src), "--engine", "pdflatex", "--out", str(out), "--strict")
        assert r.returncode == 1
        rep = json.loads(out.read_text(encoding="utf-8"))
        codes = {e["code"] for e in rep["errors"]}
        wcodes = {w["code"] for w in rep["warnings"]}
        assert "table_alignment_error" in codes
        assert "environment_mismatch" in codes
        assert "package_conflict" in codes
        assert "dangling_ref" in codes
        assert "dangling_citation" in codes
        assert "duplicate_bib_key" in wcodes
        assert "package_order_warning" in wcodes
        assert "placeholder_found" in wcodes


def test_4_log_parser_multiple_errors() -> None:
    sample_log = """
./main.tex:18: Undefined control sequence.
l.18 \\badcmd
! Extra alignment tab has been changed to \\cr.
l.31 A & B & C \\\\
LaTeX Warning: Reference `fig:x' on page 1 undefined on input line 12.
LaTeX Warning: Citation `doe2025' on page 1 undefined on input line 14.
Overfull \\hbox (14.23pt too wide) in paragraph at lines 40--45
LaTeX Warning: Label(s) may have changed. Rerun to get cross-references right.
"""
    diag = latex_tool.parse_tex_log(sample_log)
    assert len(diag["errors"]) == 2
    assert diag["errors"][0]["category"] == "undefined_control_sequence"
    assert diag["errors"][0]["line"] == 18
    assert diag["errors"][1]["category"] == "table_alignment_error"
    assert diag["errors"][1]["line"] == 31
    assert diag["undefined_references"] == ["fig:x"]
    assert diag["undefined_citations"] == ["doe2025"]
    assert diag["overfull_boxes"] == [{"pt": 14.23, "lines": "40--45", "kind": "hbox"}]
    assert diag["rerun_needed"] is True


def test_5_build_missing_engine_and_mock_e2e() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        src = root / "src"
        src.mkdir()
        (src / "main.tex").write_text(
            "\\documentclass{article}\n\\begin{document}\nAcc = 95.4\\% \\cite{k1}\n\\bibliography{refs}\n\\end{document}\n",
            encoding="utf-8",
        )
        (src / "refs.bib").write_text("@article{k1, title={T}}\n", encoding="utf-8")

        # 5a: Missing engine on PATH -> honest rc=1 report
        clean_env = {"PATH": "", "SystemRoot": os.environ.get("SystemRoot", "")}
        r_miss = run_cli(
            "build", "--src-dir", str(src), "--engine", "pdflatex",
            "--work-dir", str(root / "work1"), "--out-dir", str(root / "out1"),
            "--report", str(root / "build_miss.json"), env=clean_env,
        )
        assert r_miss.returncode == 1
        rep_miss = json.loads((root / "build_miss.json").read_text(encoding="utf-8"))
        assert rep_miss["compile_passed"] is False
        assert "pdflatex" in rep_miss["missing_tools"]

        # 5b: Mock toolchain end-to-end (pdflatex + bibtex + pdftoppm)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for tool_name, py_body in [
            ("pdflatex", """import sys, pathlib
if '--version' in sys.argv:
    print('pdfTeX 3.141592653-mock')
    sys.exit(0)
tex = [a for a in sys.argv[1:] if a.endswith('.tex')][0]
stem = pathlib.Path(tex).stem
pathlib.Path(f'{stem}.aux').write_text('\\\\relax\\n', encoding='utf-8')
pathlib.Path(f'{stem}.log').write_text('Output written on main.pdf (1 page).\\n', encoding='utf-8')
pathlib.Path(f'{stem}.pdf').write_bytes(b'%PDF-1.4\\n1 0 obj<< /Type /Page >>endobj\\n%%EOF\\n')
"""),
            ("bibtex", """import sys, pathlib
stem = sys.argv[1]
pathlib.Path(f'{stem}.blg').write_text('This is BibTeX mock\\n', encoding='utf-8')
"""),
            ("pdftoppm", """import sys, pathlib
prefix = pathlib.Path(sys.argv[-1])
prefix.parent.mkdir(parents=True, exist_ok=True)
pathlib.Path(str(prefix) + '-1.png').write_bytes(b'\\x89PNG\\r\\n\\x1a\\nmock')
"""),
        ]:
            script_py = bin_dir / f"{tool_name}_impl.py"
            script_py.write_text(py_body, encoding="utf-8")
            if os.name == "nt":
                (bin_dir / f"{tool_name}.cmd").write_text(f'@"{sys.executable}" "{script_py}" %*\r\n', encoding="utf-8")
            else:
                sh_p = bin_dir / tool_name
                sh_p.write_text(f'#!/bin/sh\n"{sys.executable}" "{script_py}" "$@"\n', encoding="utf-8")
                sh_p.chmod(0o755)

        mock_env = os.environ.copy()
        mock_env["PATH"] = str(bin_dir) + os.pathsep + mock_env.get("PATH", "")

        out_dir = root / "out_ok"
        r_ok = run_cli(
            "build", "--src-dir", str(src), "--engine", "pdflatex",
            "--work-dir", str(root / "work_ok"), "--out-dir", str(out_dir),
            "--report", str(root / "build_ok.json"), env=mock_env,
        )
        assert r_ok.returncode == 0, (root / "build_ok.json").read_text(encoding="utf-8")
        rep_ok = json.loads((root / "build_ok.json").read_text(encoding="utf-8"))
        assert rep_ok["compile_passed"] is True
        assert rep_ok["delivered_pdf"] == "main.pdf"
        assert rep_ok["preview_images"] == ["previews/page-1.png"]
        assert (out_dir / "latex_src" / "main.tex").is_file()

        # 5c: diff_check + finalize + validate
        orig = root / "orig"
        orig.mkdir()
        (orig / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\nAcc = 95.4\\% \\cite{k1}\n\\end{document}\n", encoding="utf-8")
        run_cli("diff_check", "--orig-dir", str(orig), "--new-dir", str(src), "--out", str(root / "diff.json"))
        diff_rep = json.loads((root / "diff.json").read_text(encoding="utf-8"))
        assert diff_rep["numbers_dropped_from_orig"] == []

        case_path = root / "case.json"
        case_path.write_text(json.dumps({
            "case_id": "latex-e2e-01",
            "output_contract": {"fields": {"deliverables": "dict", "build_recipe": "dict", "custom_note": "str"}},
        }), encoding="utf-8")
        draft_path = root / "draft.json"
        draft_path.write_text(json.dumps({"custom_note": "verified"}), encoding="utf-8")

        res_path = out_dir / "result.json"
        r_fin = run_cli(
            "finalize", "--case", str(case_path), "--draft", str(draft_path),
            "--build", str(root / "build_ok.json"), "--diff", str(root / "diff.json"),
            "--out", str(res_path),
        )
        assert r_fin.returncode == 0
        r_val = run_cli("validate", "--case", str(case_path), "--result", str(res_path))
        assert r_val.returncode == 0, r_val.stdout
        res_data = json.loads(res_path.read_text(encoding="utf-8"))
        assert res_data["status"] == "success"
        assert res_data["overall"] == "pass"
        assert res_data["custom_note"] == "verified"
        assert (out_dir / "build_manifest.md").is_file()


def test_6_overfull_all_variants() -> None:
    log_text = """
Overfull \\hbox (12.34pt too wide) in paragraph at lines 42--44
Overfull \\hbox (5.00pt too wide) detected at line 77
Overfull \\hbox (3.2pt too wide) in alignment at lines 60--66
Overfull \\vbox (10.00pt too high) has occurred while \\output is active at line 99
"""
    diag = latex_tool.parse_tex_log(log_text)
    assert len(diag["overfull_boxes"]) == 4, diag["overfull_boxes"]
    assert diag["overfull_boxes"][1]["lines"] == "77"
    assert diag["overfull_boxes"][2]["lines"] == "60--66"
    assert diag["overfull_boxes"][3]["kind"] == "vbox"


def test_7_siunitx_column_count() -> None:
    assert latex_tool.count_tabular_columns("l S[table-format=2.1] S[table-format=1.3]") == 3
    assert latex_tool.count_tabular_columns(r"@{}l@{\hspace{2em}}r@{}") == 2
    assert latex_tool.count_tabular_columns("l*{2}{S[table-format=1.2]}") == 3


def test_8_diff_check_percent_and_finalize_gate() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        orig = root / "orig"
        new = root / "new"
        orig.mkdir()
        new.mkdir()
        (orig / "main.tex").write_text(r"Acc = 94.2\% \cite{lamport1994}", encoding="utf-8")
        (new / "main.tex").write_text(r"Acc = 94.2", encoding="utf-8")
        diff_p = root / "diff.json"
        r = run_cli("diff_check", "--orig-dir", str(orig), "--new-dir", str(new), "--out", str(diff_p))
        assert r.returncode == 0
        diff_rep = json.loads(diff_p.read_text(encoding="utf-8"))
        assert "94.2%" in diff_rep["numbers_dropped_from_orig"], diff_rep
        assert "lamport1994" in diff_rep["cites_dropped_from_orig"], diff_rep

        case_p = root / "case.json"
        case_p.write_text(json.dumps({"case_id": "c-gate"}), encoding="utf-8")
        build_p = root / "build.json"
        build_p.write_text(json.dumps({"compile_passed": True, "diagnostics": {}}), encoding="utf-8")
        res_p = root / "result.json"
        run_cli("finalize", "--case", str(case_p), "--build", str(build_p), "--diff", str(diff_p), "--out", str(res_p))
        res = json.loads(res_p.read_text(encoding="utf-8"))
        assert res["status"] == "partial", res
        assert res["overall"] == "fail", res


def test_9_contract_fields_list_and_null_unfilled() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        case_p = root / "case.json"
        case_p.write_text(json.dumps({
            "case_id": "c-list",
            "output_contract": {"fields": ["manuscript_tex", {"name": "figure_captions", "type": "list"}]},
        }), encoding="utf-8")
        case_data = latex_tool.load_case(case_p)
        keys = latex_tool.extract_contract_keys(case_data)
        assert keys == ["manuscript_tex", "figure_captions"], keys

        res_p = root / "result.json"
        run_cli("finalize", "--case", str(case_p), "--out", str(res_p))
        res = json.loads(res_p.read_text(encoding="utf-8"))
        assert res["manuscript_tex"] is None
        assert res["figure_captions"] is None
        assert any(u.get("field") == "manuscript_tex" for u in res["uncertainty"])


def test_10_minimal_project_broken_table_detected() -> None:
    min_dir = TOOL.parent.parent / "examples" / "minimal_project"
    assert min_dir.is_dir()
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "lint.json"
        r = run_cli("lint", "--src-dir", str(min_dir), "--out", str(out), "--strict")
        assert r.returncode == 1
        rep = json.loads(out.read_text(encoding="utf-8"))
        codes = {e["code"] for e in rep["errors"]}
        wcodes = {w["code"] for w in rep["warnings"]}
        assert {"table_alignment_error", "dangling_ref", "dangling_citation"} <= codes
        assert "package_order_warning" not in wcodes, rep["warnings"]


def test_11_r1_r2_and_intentional_rewrites() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        src = root / "src"
        src.mkdir()
        (src / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\n\\SI{94.2}{\\percent}\n\\end{document}\n", encoding="utf-8")
        (src / "data.json").write_text('{"acc": 94.2}', encoding="utf-8")

        # R1: data.json preserved in latex_src (using mock pdflatex)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        impl = bin_dir / "pdflatex_impl.py"
        impl.write_text(
            "import sys, pathlib\n"
            "if '--version' in sys.argv: print('pdfTeX mock'); sys.exit(0)\n"
            "pathlib.Path('main.aux').write_text('\\\\relax\\n', encoding='utf-8')\n"
            "pathlib.Path('main.log').write_text('Output written on main.pdf (1 page).\\n', encoding='utf-8')\n"
            "pathlib.Path('main.pdf').write_bytes(b'%PDF-1.4\\n1 0 obj<< /Type /Page >>endobj\\n%%EOF\\n')\n",
            encoding="utf-8",
        )
        if os.name == "nt":
            (bin_dir / "pdflatex.cmd").write_text(f'@"{sys.executable}" "{impl}" %*\r\n', encoding="utf-8")
        else:
            sh_p = bin_dir / "pdflatex"
            sh_p.write_text(f'#!/bin/sh\n"{sys.executable}" "{impl}" "$@"\n', encoding="utf-8")
            sh_p.chmod(0o755)
        env = os.environ.copy()
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")

        out_dir = root / "out"
        r_bld = run_cli(
            "build", "--src-dir", str(src), "--engine", "pdflatex",
            "--work-dir", str(root / "wb"), "--out-dir", str(out_dir),
            "--report", str(root / "build.json"), env=env,
        )
        assert r_bld.returncode == 0
        assert (out_dir / "latex_src" / "data.json").is_file(), "R1 failed: data.json was dropped from latex_src"

        # R2: contract_specs not leaked into init skeleton or finalize result
        case_p = root / "case.json"
        case_p.write_text(json.dumps({"case_id": "c-r2", "output_contract": {"fields": {"deliverables": "dict"}}}), encoding="utf-8")
        skel_p = root / "skel.json"
        run_cli("init", "--case", str(case_p), "--out", str(skel_p))
        skel = json.loads(skel_p.read_text(encoding="utf-8"))
        assert "contract_specs" not in skel

        # 4.1: \SI{94.2}{\percent} matches 94.2\% in diff_check; intentional_rewrites allows explicit override
        orig = root / "orig"
        orig.mkdir()
        (orig / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\n94.2\\% \\cite{c1}\n\\end{document}\n", encoding="utf-8")
        diff_p = root / "diff.json"
        run_cli("diff_check", "--orig-dir", str(orig), "--new-dir", str(src), "--out", str(diff_p))
        diff_rep = json.loads(diff_p.read_text(encoding="utf-8"))
        assert "94.2%" not in diff_rep["numbers_dropped_from_orig"], diff_rep

        draft_p = root / "draft.json"
        draft_p.write_text(json.dumps({"contract_specs": {"x": 1}, "intentional_rewrites": ["c1"]}), encoding="utf-8")
        res_p = out_dir / "result.json"
        run_cli("finalize", "--case", str(case_p), "--draft", str(draft_p), "--build", str(root / "build.json"), "--diff", str(diff_p), "--out", str(res_p))
        res = json.loads(res_p.read_text(encoding="utf-8"))
        assert "contract_specs" not in res
        assert res["status"] == "success", res


def main() -> int:
    tests = [
        test_1_inspect_and_empty_input,
        test_2_lint_clean_and_valid_tabular,
        test_3_lint_catches_all_adversarial_errors,
        test_4_log_parser_multiple_errors,
        test_5_build_missing_engine_and_mock_e2e,
        test_6_overfull_all_variants,
        test_7_siunitx_column_count,
        test_8_diff_check_percent_and_finalize_gate,
        test_9_contract_fields_list_and_null_unfilled,
        test_10_minimal_project_broken_table_detected,
        test_11_r1_r2_and_intentional_rewrites,
    ]
    for fn in tests:
        fn()
        print(f"PASS: {fn.__name__}")
    print(f"\nALL {len(tests)} LATEX-WRITING REGRESSION & ADVERSARIAL SUITES PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
