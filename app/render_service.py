# -*- coding: utf-8 -*-
"""Adapter between the desktop UI and the existing handwriting renderer."""
from __future__ import annotations

import sys
import tempfile
import threading
from pathlib import Path
from typing import Iterable

_RENDER_LOCK = threading.Lock()

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from hw_engine import Handwriter  # noqa: E402
from render_notes import load_spec  # noqa: E402
from writer_profile import list_profiles  # noqa: E402
from PIL import Image  # noqa: E402


def load_spec_file(path: str | Path) -> list[tuple[str, str]]:
    """Load an existing Python or JSON spec; Python specs execute code."""
    spec_path = Path(path)
    if spec_path.suffix.lower() not in {".py", ".json"}:
        raise ValueError("高级模式只支持 .py 或 .json spec 文件")
    if not spec_path.is_file():
        raise FileNotFoundError(f"找不到 spec 文件：{spec_path}")
    return list(load_spec(str(spec_path)))


def _render_lines_unlocked(
    lines: Iterable[tuple[str, str]],
    output_path: str | Path,
    *,
    profile_id: str = "HN01",
    seed: int = 21,
    page_width: int = 1650,
    wrap_chars: int = 26,
) -> tuple[int, int]:
    from app.document import validate_lines

    normalized = validate_lines(lines)
    if profile_id not in set(list_profiles()):
        raise ValueError(f"未知字体风格：{profile_id}")
    if not 600 <= page_width <= 5000:
        raise ValueError("页面宽度应在 600 至 5000 像素之间")
    if not 8 <= wrap_chars <= 120:
        raise ValueError("自动换行字数应在 8 至 120 之间")

    destination = Path(output_path).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    fmt = destination.suffix.lower().lstrip(".")
    if fmt not in {"jpg", "jpeg", "png", "pdf"}:
        raise ValueError("输出格式只支持 JPG、PNG、PDF")

    writer = Handwriter(
        page_w=page_width,
        seed=int(seed),
        wrap_chars=wrap_chars,
        profile=profile_id,
    )
    for kind, text in normalized:
        writer.add(kind, text)

    if fmt in {"jpg", "jpeg"}:
        return writer.render(str(destination))

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as temporary:
            temporary_path = Path(temporary.name)
        size = writer.render(str(temporary_path))
        with Image.open(temporary_path) as rendered:
            rgb = rendered.convert("RGB")
            if fmt == "png":
                rgb.save(destination, format="PNG", optimize=True)
            else:
                # Current renderer creates one continuous long note image.
                rgb.save(destination, format="PDF", resolution=160.0)
        return size
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


def render_lines(*args, **kwargs) -> tuple[int, int]:
    """Serialize calls because the current formula renderer has shared module state."""
    with _RENDER_LOCK:
        return _render_lines_unlocked(*args, **kwargs)


def available_profiles() -> list[tuple[str, str]]:
    """Return (profile_id, display_name) pairs for the style selector."""
    from writer_profile import load_profile

    return [(profile_id, load_profile(profile_id).name) for profile_id in list_profiles()]
