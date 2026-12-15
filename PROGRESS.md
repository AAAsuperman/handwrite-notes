# 2.8.1 · 2026-12-15
GitHub origin/master 2fe080a 已拉取，feat/modern-editor-ui 本地改动延续 2.7.8。未发布。
scripts/gui_entry.py 三栏，主题颜色转字符串解决 Tcl_Obj 异常，主题记录保存在历史文件同目录 theme.txt。蓝羽多尺寸图标，默认 A4。源码实际渲染 1 页，切换深浅色、读取偏好已检查。仍需核对多屏任务栏、批量导出。公式以源码编辑。
本机用上级 offline281.py 和 offline281.spec。独立环境安装 requirements.txt 和 PyInstaller 后执行 python -m PyInstaller HandwriteNotes.spec。

## 2.9.16 · 2026-12-15
最大化/放大窗口时两侧栏封顶（左 460、右 380），富余宽度让给预览区，修正放大后版面左重右疏、字体卡片稀疏；默认 1460×940 窗口尺寸下的布局不变。宽度计算收进 panel_widths() 并加回归测试，19 项测试通过。构建输出位于 layout16/。

## 2.9.17 · 2026-12-15
修正 2.9.16 的失控方向：高 DPI（200%）屏上不再把 Tk 缩放硬压到 1.52，而是跟随系统 DPI（ui_scale = tk scaling / 1.333）。主窗口默认尺寸、最小尺寸、侧栏宽度、ttk 内边距、字体卡片样张、图标/开关图片、纸张缩略图都按 ui_scale 放大；最大化 2880 宽时左 893 / 右 720，与默认窗口同比例，不再出现巨大的空预览和微小控件。默认 96dpi 下行为与原布局一致，19 项测试通过。输出 layout17/。
