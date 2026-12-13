# -*- coding: utf-8 -*-
"""Document parsing and portable project-file helpers for the desktop app."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1
VALID_LINE_KINDS = {"h", "t", "m", "f", "gap"}
UNSUPPORTED_LATEX_ENV_RE = re.compile(r"\\begin\s*\{(matrix|pmatrix|bmatrix|vmatrix|Vmatrix|cases|aligned)\}")
LATEX_COMMAND_RE = re.compile(
    r"\\(?:frac|dfrac|tfrac|sqrt|sum|lim|prod|int|iint|iiint|partial|"
    r"mathrm|left|right|cdot|times|infty|to|leq|geq|approx|sim|"
    r"alpha|beta|gamma|delta|epsilon|varepsilon|theta|lambda|mu|pi|rho|"
    r"sigma|phi|varphi|Phi|Sigma|Omega|begin|end)(?=[^A-Za-z]|$)"
)


def validate_lines(lines: Iterable[tuple[str, str] | list[str]]) -> list[tuple[str, str]]:
    """Validate and normalize the engine's (kind, text) line format."""
    normalized: list[tuple[str, str]] = []
    for index, item in enumerate(lines, start=1):
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise ValueError(f"第 {index} 行必须是 [类型, 内容]")
        kind, text = item
        if not isinstance(kind, str) or kind not in VALID_LINE_KINDS:
            raise ValueError(f"第 {index} 行类型无效：{kind!r}")
        if not isinstance(text, str):
            raise ValueError(f"第 {index} 行内容必须是文本")
        normalized.append((kind, text))
    if not normalized:
        raise ValueError("笔记内容为空，请先输入文字或公式")
    return normalized


def parse_direct_text(source: str) -> list[tuple[str, str]]:
    """Parse headings, paragraphs, gaps and LaTeX from the direct editor."""
    if not isinstance(source, str):
        raise TypeError("source must be text")

    result: list[tuple[str, str]] = []
    normalized_source = source.replace("\r\n", "\n").replace("\r", "\n")
    for line_number, raw in enumerate(normalized_source.split("\n"), start=1):
        line = raw.strip()
        if not line:
            if result and result[-1][0] != "gap":
                result.append(("gap", ""))
            continue

        if line.startswith("#"):
            heading = line[1:].lstrip()
            if not heading:
                raise ValueError(f"第 {line_number} 行标题不能为空")
            result.append(("h", heading))
            continue

        unsupported = UNSUPPORTED_LATEX_ENV_RE.search(line)
        if unsupported:
            raise ValueError(
                f"第 {line_number} 行使用了暂不支持的 LaTeX 环境：{unsupported.group(1)}"
            )

        if line.startswith("$$") and line.endswith("$$") and len(line) > 4:
            result.append(("f", "$" + line[2:-2] + "$"))
            continue

        if line.count("$") % 2:
            raise ValueError(f"第 {line_number} 行的 $ 数量不匹配，请检查公式定界符")

        if "$" in line:
            if line.startswith("$") and line.endswith("$") and line.count("$") == 2:
                result.append(("f", line))
            else:
                result.append(("m", line))
            continue

        match = LATEX_COMMAND_RE.search(line)
        if match:
            prefix = line[:match.start()].rstrip()
            formula = line[match.start():].strip()
            wrapped = "$" + formula + "$"
            if prefix:
                result.append(("m", f"{prefix} {wrapped}"))
            else:
                result.append(("f", wrapped))
            continue

        result.append(("t", line))

    while result and result[-1][0] == "gap":
        result.pop()
    return validate_lines(result)


def create_project(
    *,
    mode: str,
    direct_text: str,
    advanced_lines: Iterable[tuple[str, str]] | None = None,
    profile_id: str = "HN01",
    seed: int = 21,
    page_width: int = 1650,
    wrap_chars: int = 26,
    output_format: str = "JPG",
) -> dict[str, Any]:
    if mode not in {"direct", "advanced"}:
        raise ValueError("mode must be 'direct' or 'advanced'")
    lines = validate_lines(advanced_lines) if advanced_lines else []
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "direct_text": direct_text,
        "advanced_lines": [[kind, text] for kind, text in lines],
        "profile_id": str(profile_id),
        "seed": int(seed),
        "page_width": int(page_width),
        "wrap_chars": int(wrap_chars),
        "output_format": str(output_format).upper(),
    }


def save_project(path: str | Path, project: dict[str, Any]) -> None:
    payload = dict(project)
    payload["schema_version"] = SCHEMA_VERSION
    Path(path).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_project(path: str | Path) -> dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"项目文件不是有效 JSON：{exc}") from exc

    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("不支持的项目文件版本")
    mode = payload.get("mode")
    if mode not in {"direct", "advanced"}:
        raise ValueError("项目文件中的编辑模式无效")
    direct_text = payload.get("direct_text", "")
    if not isinstance(direct_text, str):
        raise ValueError("项目文件中的 direct_text 必须是文本")
    lines = validate_lines(payload.get("advanced_lines", [])) if payload.get("advanced_lines") else []
    return create_project(
        mode=mode,
        direct_text=direct_text,
        advanced_lines=lines,
        profile_id=payload.get("profile_id", "HN01"),
        seed=payload.get("seed", 21),
        page_width=payload.get("page_width", 1650),
        wrap_chars=payload.get("wrap_chars", 26),
        output_format=payload.get("output_format", "JPG"),
    )
