"""Compare the bundled fonts using identical study-note content.

Run: python scripts/preview_font_proof.py [output-directory]
Each result is a digital font specimen, not a scan of handwritten notes.
"""
from pathlib import Path
import argparse
import json

from hw_engine import Handwriter, FONT_CJK, _cmap

FONTS = (
    ("01-xinye", "XinYeNianTi.ttf"),
    ("02-qingye", "QingYeHand.ttf"),
    ("03-huayang", "HuaYangHand.ttf"),
    ("04-shenyun", "ShenYunKai.ttf"),
    ("05-lxgw", "LXGWManHei.ttf"),
)
ROWS = (
    ("h", "概率论与电子技术"),
    ("t", "随机变量、概率分布、数学期望和方差。"),
    ("t", "测量仪器的误差来自环境与读数。"),
    ("t", "分析电路时，应先确定参考电流方向。"),
    ("t", "解题步骤：条件、公式、计算、检查。"),
    ("t", "一二三四五六七八九十，0.125，X₁=2"),
    ("f", r"$E(X)=\int_{-\infty}^{+\infty}xf(x)\mathrm{d}x$"),
    ("f", r"$D(X)=E[X^2]-(E[X])^2$"),
    ("f", r"$\lim_{n\to\infty}\sum_{k=1}^{n}\frac{1}{k^2}$"),
    ("f", r"$\Phi(s)=\frac{\omega_n^2}{s^2+2\zeta\omega_ns+\omega_n^2}$"),
)


def preview(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    font_dir = Path(FONT_CJK).parent
    report = []
    for name, filename in FONTS:
        path = font_dir / filename
        if not path.is_file():
            report.append({"font": filename, "status": "missing"})
            continue
        cmap = _cmap(str(path))
        chars = {ch for kind, line in ROWS if kind != "f"
                 for ch in line if not ch.isspace()}
        missing = None if cmap is None else sorted(ch for ch in chars if ord(ch) not in cmap)
        entry = {"font": filename, "missing_body_characters": missing,
                 "samples": [], "status": "ok"}
        for mode, jitter in (("clean", False), ("current", True)):
            writer = Handwriter(page_w=1500, margin_l=90, margin_r=90,
                                seed=42, wrap_chars=20, cjk_font=str(path),
                                paper=(255, 255, 255), jitter=jitter)
            for kind, line in ROWS:
                writer.add(kind, line)
            dest = output / f"{name}-{mode}.png"
            try:
                width, height = writer.render(str(dest))
                entry["samples"].append({"file": dest.name, "size": [width, height]})
            except Exception as exc:
                entry["status"] = "error"
                entry.setdefault("errors", []).append({"mode": mode, "message": str(exc)})
        report.append(entry)
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", default="font-proof")
    args = parser.parse_args()
    result = preview(args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if any(item["status"] != "ok" for item in result):
        raise SystemExit(1)
