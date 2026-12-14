from pathlib import Path

root = Path(SPECPATH)
fonts = [
    "HWKalam.ttf", "XinYeNianTi.ttf", "QingYeHand.ttf",
    "HuaYangHand.ttf", "ShenYunKai.ttf", "LXGWManHei.ttf",
    "YouZaiHand.ttf", "YunYan.ttf", "ZhiMangXing.ttf", "LXGWWenKai.ttf",
]
assets = [(str(root / "fonts" / file), "fonts") for file in fonts]
assets += [(str(root / folder), folder) for folder in ("assets", "examples")]
# 笔画引擎的预热缓存（没有也能跑，首次会联网取字形）
if (root / ".stroke-cache").is_dir():
    assets.append((str(root / ".stroke-cache"), ".stroke-cache"))

a = Analysis(
    [str(root / "scripts" / "gui_entry.py")],
    pathex=[str(root / "scripts")],
    datas=assets,
    hiddenimports=["matplotlib.backends.backend_agg"],
    hooksconfig={"matplotlib": {"backends": ["Agg"]}},
    excludes=["PySide6", "PyQt6", "PyQt5", "IPython", "scipy", "pandas"],
)
# The app renders pixel arrays and still images. OpenCV's optional video plugin
# is loaded only for video I/O, which the desktop application does not use.
binaries = [item for item in a.binaries if "opencv_videoio_ffmpeg" not in item[0].lower()]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, binaries, a.datas, [],
    name="HandwriteNotes-win-x64", console=False, upx=False,
    icon=str(root / "assets" / "feather.ico"),
)
