#!/usr/bin/env python3
"""Deterministic LaTeX writing, linting, multi-round reproducible build, and verification tool."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


CONTROL_FILES = {"case.json", "task.md"}
TEX_EXTS = {".tex", ".ltx"}
BIB_EXTS = {".bib"}
STYLE_EXTS = {".cls", ".sty", ".bst", ".bbx", ".cbx"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".pdf", ".eps", ".svg"}
TEXT_MATERIAL_EXTS = {".md", ".txt", ".json", ".csv", ".tsv", ".yaml", ".yml", ".log"}

CJK_PACKAGES = {"ctex", "xeCJK", "fontspec", "unicode-math"}
CONFLICT_PAIRS = [("natbib", "biblatex")]
AFTER_HYPERREF_ALLOWED = {"cleveref", "algorithm", "algorithmic", "algpseudocode", "bookmark", "hypcap"}
PLACEHOLDER_RE = re.compile(r"\b(?:TODO|TBD|FIXME|XXX)\b|\[待确认\]")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text_safe(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def strip_tex_comments(line: str) -> str:
    out: list[str] = []
    escaped = False
    for ch in line:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if ch == "\\":
            out.append(ch)
            escaped = True
            continue
        if ch == "%":
            break
        out.append(ch)
    return "".join(out)


def detect_tool_version(tool: str) -> str | None:
    exe = shutil.which(tool)
    if not exe:
        return None
    try:
        proc = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            encoding="utf-8",
            errors="replace",
        )
        first_line = (proc.stdout or proc.stderr or "").splitlines()
        return first_line[0].strip() if first_line else exe
    except Exception:
        return exe


def kpsewhich_exists(filename: str) -> bool | None:
    exe = shutil.which("kpsewhich")
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, filename], capture_output=True, text=True, timeout=5)
        return proc.returncode == 0 and bool(proc.stdout.strip())
    except Exception:
        return None


def load_case(case_path: Path | None) -> dict[str, Any]:
    if not case_path or not case_path.is_file():
        return {}
    try:
        data = json.loads(read_text_safe(case_path))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def extract_contract_specs(case_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    contract = case_data.get("output_contract")
    specs: dict[str, dict[str, Any]] = {}

    def add_field(name: str, meta: Any = None) -> None:
        if not name or name in specs:
            return
        if isinstance(meta, dict):
            specs[name] = {
                "type": meta.get("type", "any"),
                "description": meta.get("description", ""),
            }
        elif isinstance(meta, str):
            specs[name] = {"type": meta, "description": ""}
        else:
            specs[name] = {"type": "any", "description": ""}

    if isinstance(contract, dict):
        fields = contract.get("fields")
        if isinstance(fields, dict):
            for k, v in fields.items():
                add_field(str(k), v)
        elif isinstance(fields, list):
            for item in fields:
                if isinstance(item, dict) and item.get("name"):
                    add_field(str(item["name"]), item)
                elif isinstance(item, str):
                    add_field(item)
        elif isinstance(contract.get("required_fields"), list):
            for k in contract["required_fields"]:
                add_field(str(k))
        else:
            for k, v in contract.items():
                if k not in {"type", "description", "format", "notes"}:
                    add_field(str(k), v)
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, dict) and item.get("name"):
                add_field(str(item["name"]), item)
            else:
                add_field(str(item))

    if isinstance(case_data.get("required_fields"), list):
        for k in case_data["required_fields"]:
            add_field(str(k))
    return specs


def extract_contract_keys(case_data: dict[str, Any]) -> list[str]:
    return list(extract_contract_specs(case_data).keys())


def parse_packages_and_class(tex_text: str) -> dict[str, Any]:
    doc_class = None
    doc_class_opts: list[str] = []
    packages: list[dict[str, Any]] = []
    has_begin_doc = False
    has_end_doc = False
    bib_backend = "none"

    for lineno, raw_line in enumerate(tex_text.splitlines(), 1):
        line = strip_tex_comments(raw_line)
        if "\\begin{document}" in line:
            has_begin_doc = True
        if "\\end{document}" in line:
            has_end_doc = True
        m_cls = re.search(r"\\documentclass(?:\[(.*?)\])?\{([^}]+)\}", line)
        if m_cls and not doc_class:
            doc_class = m_cls.group(2).strip()
            if m_cls.group(1):
                doc_class_opts = [o.strip() for o in m_cls.group(1).split(",") if o.strip()]
        for m_pkg in re.finditer(r"\\usepackage(?:\[(.*?)\])?\{([^}]+)\}", line):
            opts = [o.strip() for o in m_pkg.group(1).split(",") if o.strip()] if m_pkg.group(1) else []
            for pkg in m_pkg.group(2).split(","):
                pkg_name = pkg.strip()
                if pkg_name:
                    packages.append({"name": pkg_name, "options": opts, "line": lineno})
                    if pkg_name == "biblatex":
                        bib_backend = "biber"
        if "\\addbibresource" in line:
            bib_backend = "biber"
        elif ("\\bibliography{" in line or "\\begin{thebibliography}" in line) and bib_backend == "none":
            bib_backend = "bibtex"

    return {
        "document_class": doc_class,
        "document_class_options": doc_class_opts,
        "packages": packages,
        "has_begin_document": has_begin_doc,
        "has_end_document": has_end_doc,
        "bib_backend": bib_backend,
    }


def has_cjk_chars(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def cmd_inspect(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir)
    if not input_dir.is_dir():
        report = {"status": "error", "error": f"input_dir not found: {input_dir}", "materials": []}
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        return 2

    files_by_kind: dict[str, list[str]] = {
        "control": [],
        "tex": [],
        "bib": [],
        "style": [],
        "image": [],
        "material": [],
        "other": [],
    }
    main_tex_candidates: list[dict[str, Any]] = []

    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(input_dir).as_posix()
        if p.name in CONTROL_FILES and p.parent == input_dir:
            files_by_kind["control"].append(rel)
            continue
        ext = p.suffix.lower()
        if ext in TEX_EXTS:
            files_by_kind["tex"].append(rel)
            text = read_text_safe(p)
            parsed = parse_packages_and_class(text)
            if parsed["document_class"] or parsed["has_begin_document"]:
                score = 0
                if p.name.lower() in {"main.tex", "paper.tex", "manuscript.tex"}:
                    score += 10
                if parsed["document_class"] and parsed["has_begin_document"]:
                    score += 5
                main_tex_candidates.append(
                    {
                        "file": rel,
                        "score": score,
                        "document_class": parsed["document_class"],
                        "packages": [pkg["name"] for pkg in parsed["packages"]],
                        "bib_backend": parsed["bib_backend"],
                        "has_cjk": has_cjk_chars(text),
                    }
                )
        elif ext in BIB_EXTS:
            files_by_kind["bib"].append(rel)
        elif ext in STYLE_EXTS:
            files_by_kind["style"].append(rel)
        elif ext in IMAGE_EXTS:
            files_by_kind["image"].append(rel)
        elif ext in TEXT_MATERIAL_EXTS:
            files_by_kind["material"].append(rel)
        else:
            files_by_kind["other"].append(rel)

    main_tex_candidates.sort(key=lambda x: (-x["score"], x["file"]))

    recommended_engine = "pdflatex"
    recommended_bib = "none"
    missing_packages: list[str] = []
    if main_tex_candidates:
        top = main_tex_candidates[0]
        pkgs = set(top["packages"])
        if pkgs & CJK_PACKAGES or top["has_cjk"]:
            recommended_engine = "xelatex"
        recommended_bib = top["bib_backend"]
        if recommended_bib == "none" and files_by_kind["bib"]:
            recommended_bib = "bibtex"

        local_styles = {Path(s).name for s in files_by_kind["style"]}
        cls_name = top["document_class"]
        if cls_name and f"{cls_name}.cls" not in local_styles:
            exists = kpsewhich_exists(f"{cls_name}.cls")
            if exists is False:
                missing_packages.append(f"{cls_name}.cls")
        for pkg in top["packages"]:
            if f"{pkg}.sty" not in local_styles:
                exists = kpsewhich_exists(f"{pkg}.sty")
                if exists is False:
                    missing_packages.append(f"{pkg}.sty")

    tools = {
        t: detect_tool_version(t)
        for t in ("pdflatex", "xelatex", "lualatex", "bibtex", "biber", "latexmk", "pdftoppm", "kpsewhich")
    }

    case_data = load_case(input_dir / "case.json")
    contract_specs = extract_contract_specs(case_data)
    contract_keys = list(contract_specs.keys())
    non_control_count = sum(len(v) for k, v in files_by_kind.items() if k != "control")
    has_contract = bool(contract_keys)
    is_usable = non_control_count > 0 or has_contract

    report = {
        "status": "ok" if is_usable else "empty_input",
        "input_dir": str(input_dir),
        "case_id": case_data.get("case_id", ""),
        "contract_keys": contract_keys,
        "contract_specs": contract_specs,
        "by_kind": files_by_kind,
        "main_tex_candidates": main_tex_candidates,
        "recommended_engine": recommended_engine,
        "recommended_bib_backend": recommended_bib,
        "missing_packages_detected": sorted(set(missing_packages)),
        "available_tools": {k: v for k, v in tools.items() if v is not None},
        "missing_tools": [k for k, v in tools.items() if v is None],
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if is_usable else 2


def _strip_brace_group(text: str, idx: int) -> int:
    """If text[idx] == '{', return index right after its matching '}'; else idx."""
    if idx >= len(text) or text[idx] != "{":
        return idx
    depth = 0
    while idx < len(text):
        if text[idx] == "{":
            depth += 1
        elif text[idx] == "}":
            depth -= 1
            if depth == 0:
                return idx + 1
        idx += 1
    return idx


def count_tabular_columns(col_spec: str) -> int | None:
    # Strip optional bracket parameters first, e.g., S[table-format=2.1] -> S
    expanded = re.sub(r"([lcrpmbXS])\[[^\]]*\]", r"\1", col_spec)
    for _ in range(5):
        new_exp = re.sub(
            r"\*\{(\d+)\}\{([^{}]*)\}",
            lambda m: m.group(2) * int(m.group(1)),
            expanded,
        )
        if new_exp == expanded:
            break
        expanded = new_exp

    cols = 0
    i = 0
    while i < len(expanded):
        ch = expanded[i]
        if ch in "@!><":
            i += 1
            if i < len(expanded) and expanded[i] == "{":
                i = _strip_brace_group(expanded, i)
            continue
        if ch in "lcrpmbXS":
            cols += 1
            i += 1
            if ch in "pmbX" and i < len(expanded) and expanded[i] == "{":
                i = _strip_brace_group(expanded, i)
            continue
        i += 1
    return cols if cols > 0 else None


def split_unescaped_amps(row: str) -> int:
    count = 0
    escaped = False
    for ch in row:
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == "&":
            count += 1
    return count


def parse_bib_keys(bib_paths: list[Path]) -> tuple[set[str], list[dict[str, Any]]]:
    keys: set[str] = set()
    duplicates: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    for bp in bib_paths:
        text = read_text_safe(bp)
        for lineno, line in enumerate(text.splitlines(), 1):
            m = re.match(r"^\s*@\w+\s*\{\s*([^,\s]+)\s*,", line)
            if m:
                k = m.group(1).strip()
                if k.lower() in {"string", "preamble", "comment"}:
                    continue
                if k in seen:
                    duplicates.append({"key": k, "file": bp.name, "line": lineno, "first_in": seen[k]})
                else:
                    seen[k] = f"{bp.name}:{lineno}"
                    keys.add(k)
    return keys, duplicates


def cmd_lint(args: argparse.Namespace) -> int:
    src_dir = Path(args.src_dir)
    if not src_dir.is_dir():
        print(f"src_dir not found: {src_dir}", file=sys.stderr)
        return 2

    engine = getattr(args, "engine", "auto")
    tex_files = sorted(
        p for p in src_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in TEX_EXTS and p.name not in CONTROL_FILES
    )
    bib_files = sorted(p for p in src_dir.rglob("*") if p.is_file() and p.suffix.lower() in BIB_EXTS)

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    bib_keys, dup_bib_keys = parse_bib_keys(bib_files)
    for d in dup_bib_keys:
        warnings.append({"code": "duplicate_bib_key", **d})

    all_labels: dict[str, str] = {}
    all_refs: list[dict[str, Any]] = []
    all_cites: list[dict[str, Any]] = []
    has_thebibliography = False
    all_packages: dict[str, int] = {}
    file_packages: dict[str, dict[str, int]] = {}
    file_hyperref_line: dict[str, int] = {}
    cjk_needed = False

    for tf in tex_files:
        rel = tf.relative_to(src_dir).as_posix()
        text = read_text_safe(tf)
        lines = text.splitlines()
        if has_cjk_chars(text):
            cjk_needed = True
        if "\\begin{thebibliography}" in text:
            has_thebibliography = True

        parsed = parse_packages_and_class(text)
        fpkgs = file_packages.setdefault(rel, {})
        for pkg in parsed["packages"]:
            name = pkg["name"]
            all_packages.setdefault(name, pkg["line"])
            fpkgs.setdefault(name, pkg["line"])
            if name in CJK_PACKAGES:
                cjk_needed = True
            if name == "hyperref" and rel not in file_hyperref_line:
                file_hyperref_line[rel] = pkg["line"]

        env_stack: list[tuple[str, int]] = []
        in_verbatim = False
        tabular_cols: int | None = None
        tabular_env_name: str | None = None
        tabular_buf: list[str] = []
        tabular_start_line = 0

        for lineno, raw_line in enumerate(lines, 1):
            if PLACEHOLDER_RE.search(raw_line):
                warnings.append({"code": "placeholder_found", "file": rel, "line": lineno, "text": raw_line.strip()[:120]})

            line = strip_tex_comments(raw_line)
            if "\\resizebox{\\textwidth}" in line or "\\resizebox{\\linewidth}" in line:
                warnings.append({"code": "resizebox_masking_table", "file": rel, "line": lineno, "message": "Avoid masking wide tables with \\resizebox; prefer tabularx/p{width}/split."})

            if in_verbatim:
                if re.search(r"\\end\{(?:verbatim|lstlisting|minted)\}", line):
                    in_verbatim = False
                continue
            if re.search(r"\\begin\{(?:verbatim|lstlisting|minted)\}", line):
                in_verbatim = True
                continue

            # Track begin/end environments
            for m_env in re.finditer(r"\\(begin|end)\{([^}]+)\}", line):
                kind, env_name = m_env.group(1), m_env.group(2).strip()
                if kind == "begin":
                    env_stack.append((env_name, lineno))
                    if env_name in {"tabular", "longtable", "tabularx"}:
                        m_spec = re.search(
                            rf"\\begin\{{{re.escape(env_name)}\}}(?:\[[^\]]*\])?(?:\{{[^}}]*\}})?\{{([^{{}}]*(?:\{{[^{{}}]*\}}[^{{}}]*)*)\}}",
                            line[m_env.start():],
                        )
                        if env_name == "tabularx":
                            m_spec = re.search(r"\\begin\{tabularx\}\{[^}]+\}\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", line[m_env.start():])
                        elif env_name in {"tabular", "longtable"}:
                            m_spec = re.search(rf"\\begin\{{{env_name}\}}(?:\[[^\]]*\])?\{{([^{{}}]*(?:\{{[^{{}}]*\}}[^{{}}]*)*)\}}", line[m_env.start():])
                        if m_spec:
                            tabular_cols = count_tabular_columns(m_spec.group(1))
                            tabular_env_name = env_name
                            tabular_buf = []
                            tabular_start_line = lineno
                else:
                    if tabular_env_name == env_name and tabular_cols is not None:
                        tabular_cols = None
                        tabular_env_name = None
                        tabular_buf = []
                    if not env_stack:
                        errors.append({"code": "environment_mismatch", "file": rel, "line": lineno, "message": f"Unexpected \\end{{{env_name}}} with empty stack"})
                    else:
                        top_env, top_line = env_stack.pop()
                        if top_env != env_name:
                            errors.append({"code": "environment_mismatch", "file": rel, "line": lineno, "message": f"\\begin{{{top_env}}} at line {top_line} closed by \\end{{{env_name}}}"})

            # Check tabular row column counts on lines terminated by \\
            if tabular_cols is not None and tabular_env_name:
                # Skip the \begin{tabular...} line itself if it has no cell data
                if not re.search(rf"\\begin\{{{tabular_env_name}\}}", line):
                    tabular_buf.append(line)
                    if "\\\\" in line:
                        row_str = " ".join(tabular_buf).split("\\\\")[0]
                        tabular_buf = []
                        if "\\multicolumn" not in row_str and row_str.strip():
                            amps = split_unescaped_amps(row_str)
                            if amps + 1 > tabular_cols:
                                errors.append({
                                    "code": "table_alignment_error",
                                    "file": rel,
                                    "line": lineno,
                                    "message": f"Row has {amps + 1} columns ({amps} '&'), expected <= {tabular_cols} in {tabular_env_name} starting at line {tabular_start_line}",
                                })

            # Labels, refs, cites
            for m_lbl in re.finditer(r"\\label\{([^}]+)\}", line):
                lbl = m_lbl.group(1).strip()
                if lbl in all_labels:
                    warnings.append({"code": "duplicate_label", "file": rel, "line": lineno, "key": lbl, "first_in": all_labels[lbl]})
                else:
                    all_labels[lbl] = f"{rel}:{lineno}"

            for m_ref in re.finditer(r"\\(?:eq|auto|page|c|C)?ref\{([^}]+)\}", line):
                for rk in m_ref.group(1).split(","):
                    rk = rk.strip()
                    if rk:
                        all_refs.append({"key": rk, "file": rel, "line": lineno})

            for m_cite in re.finditer(r"\\(?:cite|citep|citet|parencite|textcite|autocite|footcite)\*?(?:\[[^\]]*\])*\{([^}]+)\}", line):
                for ck in m_cite.group(1).split(","):
                    ck = ck.strip()
                    if ck:
                        all_cites.append({"key": ck, "file": rel, "line": lineno})

        for unclosed_env, unclosed_line in env_stack:
            errors.append({"code": "environment_mismatch", "file": rel, "line": unclosed_line, "message": f"Unclosed \\begin{{{unclosed_env}}}"})

    # Package conflicts and order
    for p1, p2 in CONFLICT_PAIRS:
        if p1 in all_packages and p2 in all_packages:
            errors.append({"code": "package_conflict", "message": f"Mutually exclusive packages loaded: {p1} (line {all_packages[p1]}) and {p2} (line {all_packages[p2]})"})

    for frel, hline in file_hyperref_line.items():
        for pkg, pline in file_packages.get(frel, {}).items():
            if pkg != "hyperref" and pkg not in AFTER_HYPERREF_ALLOWED and pline > hline:
                warnings.append({"code": "package_order_warning", "file": frel, "line": pline, "message": f"Package '{pkg}' loaded after 'hyperref' (line {hline}) in {frel}; usually hyperref should load near the end."})

    if engine == "pdflatex" and cjk_needed:
        errors.append({"code": "engine_mismatch", "message": "CJK characters or fontspec/xeCJK/ctex detected; use xelatex or lualatex instead of pdflatex."})

    for ref in all_refs:
        if ref["key"] not in all_labels:
            errors.append({"code": "dangling_ref", **ref, "message": f"Reference '{ref['key']}' has no matching \\label"})

    if bib_files and not has_thebibliography:
        for cite in all_cites:
            if cite["key"] not in bib_keys:
                errors.append({"code": "dangling_citation", **cite, "message": f"Citation '{cite['key']}' not found in .bib files"})

    report = {
        "status": "passed" if not errors else "failed",
        "src_dir": str(src_dir),
        "tex_files_checked": len(tex_files),
        "bib_files_checked": len(bib_files),
        "labels_count": len(all_labels),
        "refs_count": len(all_refs),
        "cites_count": len(all_cites),
        "errors": errors,
        "warnings": warnings,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    if getattr(args, "strict", False) and errors:
        return 1
    return 0


def classify_tex_error(msg: str) -> str:
    low = msg.lower()
    if "undefined control sequence" in low:
        return "undefined_control_sequence"
    if "not found" in low and (".cls" in low or ".sty" in low or "file `" in low):
        return "missing_package_or_cls"
    if "fontspec" in low or "font" in low and ("not found" in low or "cannot be found" in low):
        return "engine_mismatch_or_missing_font"
    if "missing $" in low or "forgotten $" in low or "math mode" in low:
        return "math_mode_error"
    if "extra alignment tab" in low or "misplaced \\noalign" in low:
        return "table_alignment_error"
    if "ended by \\end" in low or "environment" in low and "undefined" in low:
        return "environment_mismatch"
    if "emergency stop" in low:
        return "emergency_stop"
    return "tex_compile_error"


def parse_tex_log(log_text: str) -> dict[str, Any]:
    lines = log_text.splitlines()
    errors: list[dict[str, Any]] = []
    undefined_refs: list[str] = []
    undefined_cites: list[str] = []
    overfull_boxes: list[dict[str, Any]] = []
    rerun_needed = False

    i = 0
    while i < len(lines):
        line = lines[i]
        # -file-line-error style: ./main.tex:42: Undefined control sequence.
        m_fle = re.match(r"^([^\s:]+\.tex):(\d+):\s*(.+)$", line)
        if m_fle:
            msg = m_fle.group(3).strip()
            errors.append({
                "file": m_fle.group(1),
                "line": int(m_fle.group(2)),
                "category": classify_tex_error(msg),
                "message": msg,
            })
            i += 1
            continue

        # Traditional ! Error style
        if line.startswith("! "):
            msg = line[2:].strip()
            err_line = None
            for j in range(i + 1, min(i + 8, len(lines))):
                m_l = re.match(r"^l\.(\d+)\b", lines[j])
                if m_l:
                    err_line = int(m_l.group(1))
                    break
            errors.append({
                "file": None,
                "line": err_line,
                "category": classify_tex_error(msg),
                "message": msg,
            })
            i += 1
            continue

        m_ref = re.search(r"LaTeX Warning: Reference `([^']+)' on page \S+ undefined", line)
        if m_ref:
            undefined_refs.append(m_ref.group(1))

        m_cite = re.search(r"LaTeX Warning: Citation `([^']+)' on page \S+ undefined", line)
        if m_cite:
            undefined_cites.append(m_cite.group(1))

        for pat in (
            r"Overfull \\hbox \(([0-9.]+)pt too wide\) in paragraph at lines (\d+(?:--\d+)?)",
            r"Overfull \\hbox \(([0-9.]+)pt too wide\) (?:detected at line|in alignment at lines) (\d+(?:--\d+)?)",
            r"Overfull \\vbox \(([0-9.]+)pt too high\)[^\n]*?(?:at lines? (\d+(?:--\d+)?))?",
        ):
            m_ovf = re.search(pat, line)
            if m_ovf:
                overfull_boxes.append({
                    "pt": float(m_ovf.group(1)),
                    "lines": m_ovf.group(2) or "?",
                    "kind": "vbox" if "vbox" in pat else "hbox",
                })
                break

        if "Rerun to get cross-references right" in line or "Rerun to get citations" in line:
            rerun_needed = True

        i += 1

    return {
        "errors": errors,
        "undefined_references": sorted(set(undefined_refs)),
        "undefined_citations": sorted(set(undefined_cites)),
        "overfull_boxes": overfull_boxes,
        "rerun_needed": rerun_needed,
    }


def estimate_pdf_pages(pdf_path: Path) -> int | None:
    try:
        raw = pdf_path.read_bytes()
        matches = re.findall(rb"/Type\s*/Page\b", raw)
        return len(matches) if matches else None
    except Exception:
        return None


def cmd_build(args: argparse.Namespace) -> int:
    src_dir = Path(args.src_dir)
    out_dir = Path(args.out_dir)
    work_build = Path(args.work_dir)
    report_path = Path(args.report)
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    if work_build.exists():
        shutil.rmtree(work_build)
    shutil.copytree(src_dir, work_build, ignore=shutil.ignore_patterns(*CONTROL_FILES))

    main_tex_rel = args.main_tex
    if not main_tex_rel:
        texs = sorted(work_build.rglob("*.tex"))
        for cand in texs:
            if "\\documentclass" in read_text_safe(cand):
                main_tex_rel = cand.relative_to(work_build).as_posix()
                break
        if not main_tex_rel and texs:
            main_tex_rel = texs[0].relative_to(work_build).as_posix()

    if not main_tex_rel or not (work_build / main_tex_rel).is_file():
        report = {"compile_passed": False, "status_reason": "No main .tex file found", "commands_executed": [], "diagnostics": {}}
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        return 1

    main_tex_path = work_build / main_tex_rel
    tex_text = read_text_safe(main_tex_path)
    parsed = parse_packages_and_class(tex_text)

    engine = args.engine
    if engine == "auto":
        pkgs = {p["name"] for p in parsed["packages"]}
        engine = "xelatex" if (pkgs & CJK_PACKAGES or has_cjk_chars(tex_text)) else "pdflatex"

    bib_backend = parsed["bib_backend"]
    if bib_backend == "none" and list(work_build.rglob("*.bib")):
        bib_backend = "bibtex"

    engine_exe = shutil.which(engine)
    if not engine_exe:
        report = {
            "compile_passed": False,
            "engine": engine,
            "engine_version": None,
            "bib_backend": bib_backend,
            "missing_tools": [engine],
            "status_reason": f"Required TeX engine '{engine}' is not installed in PATH.",
            "commands_executed": [],
            "diagnostics": {},
        }
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        return 1

    stem = main_tex_path.stem
    cwd = main_tex_path.parent
    commands_executed: list[dict[str, Any]] = []
    last_rc = 0
    aux_path = cwd / f"{stem}.aux"
    prev_aux_hash = None

    def run_step(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
        commands_executed.append({"cmd": " ".join(cmd), "returncode": proc.returncode})
        return proc

    engine_cmd = [engine_exe, "-interaction=nonstopmode", "-file-line-error", main_tex_path.name]
    proc1 = run_step(engine_cmd)
    last_rc = proc1.returncode
    if aux_path.is_file():
        prev_aux_hash = sha256_file(aux_path)

    # Bibliography pass if needed
    blg_warnings: list[str] = []
    if bib_backend in {"bibtex", "biber"}:
        bib_exe = shutil.which(bib_backend)
        if bib_exe:
            run_step([bib_exe, stem])
            blg_path = cwd / f"{stem}.blg"
            if blg_path.is_file():
                for bl in read_text_safe(blg_path).splitlines():
                    if "Warning--" in bl or "ERROR" in bl:
                        blg_warnings.append(bl.strip())

    # Additional convergence rounds
    max_rounds = max(2, int(args.max_rounds))
    for _ in range(max_rounds - 1):
        proc_n = run_step(engine_cmd)
        last_rc = proc_n.returncode
        cur_hash = sha256_file(aux_path) if aux_path.is_file() else None
        log_now = read_text_safe(cwd / f"{stem}.log") if (cwd / f"{stem}.log").is_file() else ""
        if cur_hash and cur_hash == prev_aux_hash and "Rerun to get" not in log_now:
            break
        prev_aux_hash = cur_hash

    log_path = cwd / f"{stem}.log"
    diagnostics = parse_tex_log(read_text_safe(log_path)) if log_path.is_file() else {"errors": [], "undefined_references": [], "undefined_citations": [], "overfull_boxes": [], "rerun_needed": False}
    diagnostics["bib_warnings"] = blg_warnings

    pdf_work = cwd / f"{stem}.pdf"
    compile_passed = last_rc == 0 and pdf_work.is_file() and pdf_work.stat().st_size > 0 and not diagnostics["errors"]

    delivered_pdf = None
    pdf_sha = None
    pdf_pages = None
    previews: list[str] = []

    if pdf_work.is_file() and pdf_work.stat().st_size > 0:
        out_pdf = out_dir / f"{stem}.pdf"
        shutil.copy2(pdf_work, out_pdf)
        delivered_pdf = out_pdf.name
        pdf_sha = sha256_file(out_pdf)
        pdf_pages = estimate_pdf_pages(out_pdf)

        pdftoppm_exe = shutil.which("pdftoppm")
        if pdftoppm_exe:
            prev_dir = out_dir / "previews"
            prev_dir.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [pdftoppm_exe, "-png", "-r", "150", "-f", "1", "-l", "5", str(out_pdf), str(prev_dir / "page")],
                capture_output=True,
                timeout=60,
            )
            previews = [p.relative_to(out_dir).as_posix() for p in sorted(prev_dir.glob("page*.png"))]

    # Copy editable clean source to out_dir/latex_src (skip build artifacts/reports)
    src_out = out_dir / "latex_src"
    if src_out.exists():
        shutil.rmtree(src_out)
    shutil.copytree(
        src_dir,
        src_out,
        ignore=shutil.ignore_patterns(
            *CONTROL_FILES,
            "*.aux", "*.log", "*.blg", "*.bbl", "*.toc", "*.out",
            "lint_report.json", "build_report.json", "diff_report.json", "case_brief.json", "qa_report.json",
        ),
    )

    report = {
        "compile_passed": compile_passed,
        "main_tex": main_tex_rel,
        "engine": engine,
        "engine_version": detect_tool_version(engine),
        "bib_backend": bib_backend,
        "packages": [p["name"] for p in parsed["packages"]],
        "rounds_executed": len([c for c in commands_executed if engine in c["cmd"]]),
        "commands_executed": commands_executed,
        "delivered_pdf": delivered_pdf,
        "pdf_sha256": pdf_sha,
        "pdf_pages": pdf_pages,
        "preview_images": previews,
        "editable_src_dir": "latex_src",
        "diagnostics": diagnostics,
        "status_reason": "Compile succeeded" if compile_passed else f"Compile finished with rc={last_rc} and {len(diagnostics['errors'])} error(s)",
    }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if compile_passed else 1


def extract_numbers_and_cites(directory: Path) -> tuple[set[str], set[str]]:
    nums: set[str] = set()
    cites: set[str] = set()
    for p in sorted(directory.rglob("*")):
        if not p.is_file() or p.name in CONTROL_FILES:
            continue
        if p.suffix.lower() not in (TEX_EXTS | {".md", ".txt", ".csv"}):
            continue
        text = read_text_safe(p).replace(r"\%", "%")
        # Normalize siunitx percentage macros like \SI{94.2}{\percent} or \qty{94.2}{\percent} -> 94.2%
        text = re.sub(r"\\(?:SI|qty)\{([^}]+)\}\{\\percent\}", r"\1%", text)
        for m in re.finditer(r"(?<![A-Za-z0-9_.])(\d+\.\d+%?|\d+%|(?:\d+(?:\.\d+)?[eE][+-]?\d+)|\d{3,}%?)", text):
            nums.add(m.group(1))
        for m in re.finditer(r"\\(?:cite|citep|citet|parencite|textcite)\*?\{([^}]+)\}", text):
            for ck in m.group(1).split(","):
                if ck.strip():
                    cites.add(ck.strip())
    return nums, cites


def cmd_diff_check(args: argparse.Namespace) -> int:
    orig_dir = Path(args.orig_dir)
    new_dir = Path(args.new_dir)
    orig_nums, orig_cites = extract_numbers_and_cites(orig_dir)
    new_nums, new_cites = extract_numbers_and_cites(new_dir)

    changed_files: list[dict[str, Any]] = []
    for np in sorted(new_dir.rglob("*")):
        if not np.is_file() or np.name in CONTROL_FILES or np.suffix.lower() not in (TEX_EXTS | BIB_EXTS):
            continue
        rel = np.relative_to(new_dir).as_posix()
        op = orig_dir / rel
        if not op.is_file():
            changed_files.append({"file": rel, "change_type": "added", "added_lines": len(read_text_safe(np).splitlines()), "removed_lines": 0})
            continue
        o_lines = read_text_safe(op).splitlines()
        n_lines = read_text_safe(np).splitlines()
        if o_lines != n_lines:
            diff = list(difflib.unified_diff(o_lines, n_lines, lineterm=""))
            added = sum(1 for d in diff if d.startswith("+") and not d.startswith("+++"))
            removed = sum(1 for d in diff if d.startswith("-") and not d.startswith("---"))
            changed_files.append({"file": rel, "change_type": "modified", "added_lines": added, "removed_lines": removed})

    report = {
        "changed_files": changed_files,
        "numbers_only_in_new": sorted(new_nums - orig_nums),
        "numbers_dropped_from_orig": sorted(orig_nums - new_nums),
        "cites_only_in_new": sorted(new_cites - orig_cites),
        "cites_dropped_from_orig": sorted(orig_cites - new_cites),
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    case_data = load_case(Path(args.case))
    contract_specs = extract_contract_specs(case_data)
    skeleton: dict[str, Any] = {
        "case_id": case_data.get("case_id", ""),
        "status": "partial",
        "status_reason": "Initialized skeleton; pending build and verification.",
        "deliverables": {},
        "build_recipe": {},
        "diagnostics": {},
        "source_mappings": [],
        "changes": [],
        "missing_materials": [],
        "uncertainty": [],
    }
    for k in contract_specs:
        skeleton.setdefault(k, None)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(skeleton, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    case_data = load_case(Path(args.case)) if args.case else {}
    contract_keys = extract_contract_keys(case_data)

    draft = json.loads(read_text_safe(Path(args.draft))) if args.draft and Path(args.draft).is_file() else {}
    draft.pop("contract_specs", None)
    lint_rep = json.loads(read_text_safe(Path(args.lint))) if args.lint and Path(args.lint).is_file() else {}
    build_rep = json.loads(read_text_safe(Path(args.build))) if args.build and Path(args.build).is_file() else {}
    diff_rep = json.loads(read_text_safe(Path(args.diff))) if args.diff and Path(args.diff).is_file() else {}

    compile_ok = bool(build_rep.get("compile_passed", False))
    lint_errors = lint_rep.get("errors", [])
    build_diag = build_rep.get("diagnostics", {})
    undef_refs = build_diag.get("undefined_references", [])
    undef_cites = build_diag.get("undefined_citations", [])
    rewrites = set(str(x) for x in draft.get("intentional_rewrites", []) if x is not None)
    dropped_nums = [x for x in diff_rep.get("numbers_dropped_from_orig", []) if x not in rewrites]
    dropped_cites = [x for x in diff_rep.get("cites_dropped_from_orig", []) if x not in rewrites]

    if getattr(args, "status", None) == "refused":
        status = "refused"
        overall = "fail"
        reason = args.reason or "Insufficient input materials."
    elif (
        compile_ok
        and not lint_errors
        and not undef_refs
        and not undef_cites
        and not dropped_nums
        and not dropped_cites
    ):
        status = "success"
        overall = "pass"
        reason = "Build converged cleanly with zero lint/compile errors, zero undefined references, and zero dropped numbers/citations."
    elif build_rep or draft or diff_rep:
        status = "partial"
        overall = "fail"
        reasons = []
        if not compile_ok:
            reasons.append(build_rep.get("status_reason", "compile not passed"))
        if lint_errors:
            reasons.append(f"{len(lint_errors)} lint error(s)")
        if undef_refs or undef_cites:
            reasons.append(f"{len(undef_refs)} undefined ref(s), {len(undef_cites)} undefined cite(s)")
        if dropped_nums:
            reasons.append(f"{len(dropped_nums)} numeric value(s) lost: {dropped_nums[:5]}")
        if dropped_cites:
            reasons.append(f"{len(dropped_cites)} citation(s) lost: {dropped_cites[:5]}")
        reason = "; ".join(reasons) or "Partial deliverable."
    else:
        status = "failed"
        overall = "fail"
        reason = "No build report or draft available."

    out_path = Path(args.out)
    out_dir = out_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    result: dict[str, Any] = {
        "case_id": case_data.get("case_id", draft.get("case_id", "")),
        "status": status,
        "case_status": status,
        "overall": overall,
        "status_reason": reason,
        "deliverables": {
            "editable_src_dir": build_rep.get("editable_src_dir", draft.get("editable_src_dir")),
            "compiled_pdf": build_rep.get("delivered_pdf"),
            "preview_images": build_rep.get("preview_images", []),
            "build_manifest": "build_manifest.md",
        },
        "build_recipe": {
            "main_tex": build_rep.get("main_tex"),
            "engine": build_rep.get("engine"),
            "engine_version": build_rep.get("engine_version"),
            "bib_backend": build_rep.get("bib_backend"),
            "packages": build_rep.get("packages", []),
            "rounds_executed": build_rep.get("rounds_executed", 0),
            "commands_executed": build_rep.get("commands_executed", []),
            "pdf_sha256": build_rep.get("pdf_sha256"),
            "pdf_pages": build_rep.get("pdf_pages"),
        },
        "diagnostics": {
            "lint_errors": lint_errors,
            "lint_warnings": lint_rep.get("warnings", []),
            "compile_errors": build_diag.get("errors", []),
            "undefined_references": undef_refs,
            "undefined_citations": undef_cites,
            "overfull_boxes": build_diag.get("overfull_boxes", []),
            "bib_warnings": build_diag.get("bib_warnings", []),
        },
        "changes": draft.get("changes", diff_rep.get("changed_files", [])),
        "source_mappings": draft.get("source_mappings", []),
        "missing_materials": draft.get("missing_materials", []),
        "uncertainty": draft.get("uncertainty", []),
        "manual_confirm_items": draft.get("manual_confirm_items", []),
    }

    # Preserve all draft fields and honestly mark unfilled contract keys as None
    uncertainty = list(result.get("uncertainty", []))
    for k, v in draft.items():
        if k not in result:
            result[k] = v
    for k in contract_keys:
        if k not in result:
            result[k] = None
            uncertainty.append({"field": k, "reason": "not produced by tool; agent must fill"})
    result["uncertainty"] = uncertainty

    manifest_lines = [
        f"# Build & Source Manifest ({result['case_id'] or 'unknown-case'})",
        "",
        f"- **Status**: `{status}` (`overall={overall}`)",
        f"- **Reason**: {reason}",
        f"- **Engine**: `{result['build_recipe'].get('engine')}` ({result['build_recipe'].get('engine_version') or 'unknown'})",
        f"- **Main TeX**: `{result['build_recipe'].get('main_tex')}`",
        f"- **Rounds**: {result['build_recipe'].get('rounds_executed')}",
        f"- **Compiled PDF**: `{result['deliverables'].get('compiled_pdf')}` (SHA256: `{result['build_recipe'].get('pdf_sha256')}`)",
        "",
        "## Commands Executed",
    ]
    for cmd in result["build_recipe"].get("commands_executed", []):
        manifest_lines.append(f"- `{cmd.get('cmd')}` -> rc={cmd.get('returncode')}")
    manifest_lines.extend(["", "## Diagnostics Summary", f"- Lint errors: {len(lint_errors)}", f"- Compile errors: {len(build_diag.get('errors', []))}", f"- Undefined refs/cites: {len(undef_refs)}/{len(undef_cites)}", f"- Overfull hboxes: {len(build_diag.get('overfull_boxes', []))}"])
    (out_dir / "build_manifest.md").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")

    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    case_data = load_case(Path(args.case)) if args.case else {}
    res_path = Path(args.result)
    if not res_path.is_file():
        print("result.json missing", file=sys.stderr)
        return 1
    result = json.loads(read_text_safe(res_path))
    issues: list[str] = []

    expected_id = case_data.get("case_id")
    if expected_id and result.get("case_id") != expected_id:
        issues.append(f"case_id mismatch: expected {expected_id}, got {result.get('case_id')}")

    for k in extract_contract_keys(case_data):
        if k not in result:
            issues.append(f"missing output_contract key: {k}")

    if result.get("overall") == "fail" and result.get("status") == "success":
        issues.append("inconsistent status: overall=fail cannot have status=success")

    out_dir = res_path.parent
    deliv = result.get("deliverables", {})
    if isinstance(deliv, dict):
        pdf = deliv.get("compiled_pdf")
        if pdf and not (out_dir / pdf).is_file():
            issues.append(f"declared compiled_pdf missing: {pdf}")
        src_d = deliv.get("editable_src_dir")
        if src_d and not (out_dir / src_d).is_dir():
            issues.append(f"declared editable_src_dir missing: {src_d}")
        manifest = deliv.get("build_manifest")
        if manifest and not (out_dir / manifest).is_file():
            issues.append(f"declared build_manifest missing: {manifest}")

    if issues:
        print(json.dumps({"valid": False, "issues": issues}, ensure_ascii=False))
        return 1
    print(json.dumps({"valid": True, "issues": []}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="LaTeX writing & reproducible build verification tool")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp_ins = sub.add_parser("inspect")
    sp_ins.add_argument("--input-dir", required=True)
    sp_ins.add_argument("--out", required=True)

    sp_lint = sub.add_parser("lint")
    sp_lint.add_argument("--src-dir", required=True)
    sp_lint.add_argument("--engine", default="auto")
    sp_lint.add_argument("--out", required=True)
    sp_lint.add_argument("--strict", action="store_true")

    sp_bld = sub.add_parser("build")
    sp_bld.add_argument("--src-dir", required=True)
    sp_bld.add_argument("--main-tex", default="")
    sp_bld.add_argument("--engine", default="auto")
    sp_bld.add_argument("--max-rounds", type=int, default=4)
    sp_bld.add_argument("--work-dir", default="/app/work/build")
    sp_bld.add_argument("--out-dir", default="/app/output")
    sp_bld.add_argument("--report", required=True)

    sp_diff = sub.add_parser("diff_check")
    sp_diff.add_argument("--orig-dir", required=True)
    sp_diff.add_argument("--new-dir", required=True)
    sp_diff.add_argument("--out", required=True)

    sp_init = sub.add_parser("init")
    sp_init.add_argument("--case", required=True)
    sp_init.add_argument("--out", required=True)

    sp_fin = sub.add_parser("finalize")
    sp_fin.add_argument("--case", required=True)
    sp_fin.add_argument("--draft", default="")
    sp_fin.add_argument("--lint", default="")
    sp_fin.add_argument("--build", default="")
    sp_fin.add_argument("--diff", default="")
    sp_fin.add_argument("--status", default="")
    sp_fin.add_argument("--reason", default="")
    sp_fin.add_argument("--out", required=True)

    sp_val = sub.add_parser("validate")
    sp_val.add_argument("--case", required=True)
    sp_val.add_argument("--result", required=True)

    return p


def main() -> int:
    args = build_parser().parse_args()
    dispatch = {
        "inspect": cmd_inspect,
        "lint": cmd_lint,
        "build": cmd_build,
        "diff_check": cmd_diff_check,
        "init": cmd_init,
        "finalize": cmd_finalize,
        "validate": cmd_validate,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
