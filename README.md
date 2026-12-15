# 手迹工坊 HandwriteNotes

把文字 / LaTeX 渲染成「真人手写风格」的学习笔记图片（中文 · 公式 · 符号）。
笔画级手写引擎：同一个字每次出现都略有不同，公式也用同一支笔写。

## 下载（Windows 免安装）

**[⬇ 最新版 v2.9.17 exe](https://github.com/AAAsuperman/handwrite-notes/releases/download/v2.9.17/HandwriteNotes-v2.9.17-win-x64.exe)**  ·  [源码包](https://github.com/AAAsuperman/handwrite-notes/releases/download/v2.9.17/HandwriteNotes-v2.9.17-source.zip)  ·  [Releases 页面](https://github.com/AAAsuperman/handwrite-notes/releases)

双击直接运行，不需要安装 Python；完全离线、不联网、不注册、不需要 API / token。

## 功能

- **笔画手写**：汉字按笔画中线逐笔渲染（笔压 / 倾斜 / 弧度 / 每字不同）
- **公式笔画化**：`\frac` `\sum` `\int` `\sqrt` `\hat` `\bmatrix` … 和正文同一支笔
- **LaTeX 方言**：`\[ \]`、`\( \)`、`aligned`、`boxed`、`operatorname`、Markdown 表格 `|---|`
- **9 种手写字体** + 8 种风格（玲珑 / 工整 / 标准 / 自然 / 行书 / 松散 / 潦草 / 瘦长 / 扁圆）
- **纸张**：横线 / 方格 / 空白 / 点阵，也可以**导入自己的纸张照片**并自动对齐横线
- **同字变化**：关闭 / 标准 / 明显 / 很强
- **现代三栏界面**：正文编辑 / 导入模板 / 批量生成，浅色 / 深色 / 跟随系统主题
- **纸面预览**：内嵌预览，适应宽度 / 整页 / 50%~150%，滚轮缩放、拖动平移、自动预览
- **高 DPI 自适应**：系统 200% 缩放下界面整体放大，最大化后三栏比例不变
- **长文分页与批量生成**：长笔记按 A4 自动分页；多个 UTF-8 TXT 可一次导出
- **导出**：单张 / 分页 / 批量 / 生成记录 / 每次换种子

## 快速开始（从源码跑）

```bash
git clone https://github.com/AAAsuperman/handwrite-notes.git
cd handwrite-notes
pip install pillow numpy opencv-python matplotlib fonttools

python3.11 scripts/render_notes.py examples/prob_4_4.py out.jpg
```

输出 `out.jpg`，固定 seed 可复现（两次渲染 MD5 一致）。

## 图形界面（GUI）版 —— 小白直接用

`scripts/gui_entry.py` 是带窗口的版本，不需要命令行、不需要懂 spec 格式：

```bash
pip install pillow numpy opencv-python matplotlib fonttools
python scripts/gui_entry.py
```

- 「正文编辑」：左侧直接打字/粘贴（支持 `# 标题`、`$...$` 公式），点「导出图片」或「预览效果」出图
- 「导入模板」：用 `.py`/`.json` 内容清单精确控制每行排版，可一键生成模板
- 「批量生成」：选择多个 UTF-8 TXT，一次导出到指定文件夹
- 完全离线、不联网、不注册、不要任何 API / token

中文里夹 LaTeX 命令也能正常写，例如 `⑤【高数｜麦克劳林 \ln(1+x)】`、
`设随机变量 \lambda=2 服从泊松分布`，程序会自动把命令段当公式、汉字当手写中文分别渲染。

### 打包成独立 exe

先建虚拟环境并装依赖 + `pyinstaller`，然后运行仓库根目录的 `build_exe.bat`
（或执行下面这条命令）：

```bash
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --clean HandwriteNotes.spec
```

生成的 `dist/HandwriteNotes-v2.9.17-win-x64.exe` 拷给别人双击即可用，免装 Python。
打包只收录界面使用的字体和图标，并省去 OpenCV 的视频插件。

详细操作见 `GUI使用说明.txt`。

## 用作 Agent Skill

把整个目录放到 `~/.codebuddy/skills/handwrite-notes/`（或任意 agent 的 skills 目录），agent 读 `SKILL.md` 即可按规范调用。跨 agent 通用：只要能读 `SKILL.md` + 跑 Python 脚本。

## 内容格式

写一个 spec 文件，`LINES` 里每项是 `(行类型, 内容)`：

```python
LINES = [
    ('h', '4-4 1.'),                                    # 题号/标题
    ('t', '解：设第 i 次掷骰子的点数为 X₁，则'),          # 纯文字（可含 ₁₂₃₄、°′″、希腊字母）
    ('m', '由切比雪夫不等式，$P(|X-14|<4)\\geq 1-\\frac{D(X)}{4^2}$'),  # 文字 + $公式$ 混排
    ('f', '$E(X)=14,\\quad D(X)=4\\times\\frac{35}{12}$'),               # 整行公式
    ('gap', ''),                                        # 空行
]
```

也支持 JSON：`[["h","题号"],["t","文字"]]`。

- 简单算式（`E(X)=14`、`X~B(100,0.2)`、`ρ_xy=-0.5`）**直接写在 `t` 行**，别包 `$...$`
- 只有需要**分式 / 根号 / 求和 / 上下标 / 极限**时才用 `$...$`

可选参数：`--seed 21 --width 1650 --wrap 26`

## 技术路线

**字体轮廓 + 低频位移场**。不做骨架提取、不做逐笔重绘（已验证会翻车：汉字又丑又抖，密集字丢笔粘连）。

| 内容 | 做法 |
|---|---|
| 中文 / 数字 / 希腊字母 / 符号 | 新叶念体轮廓 + 低频位移场（汉字 amp 0.42、ASCII 0.18，不旋转） |
| 公式里的字母数字 | mathtext + 手写英文字体 Kalam |
| **公式结构**（根号/分式/大括号/上下限） | `scripts/hw_formula.py` **自己手绘** —— mathtext 原生的根号/分数线是印刷体几何形状，线宽只有字母笔画一半（实测 2px vs 5px），一眼就假 |
| 纸张 / 墨色 / 断行 / 符号对齐 | 固定暖白纸 `(253,252,248)`、固定墨色 `(22,22,25)`、四类符号垂直对齐 |

## 目录

```
SKILL.md                  # agent 入口说明
HANDOFF.md                # 交接说明
GUI使用说明.txt            # GUI 版图文操作说明
build_exe.bat             # 一键打包 exe（Windows）
scripts/
  gui_entry.py            # 图形界面入口（打包 exe 用这个）
  render_notes.py         # 渲染入口（CLI）
  hw_engine.py            # 字形/纸张/逐字符排版
  hw_formula.py           # 手绘公式排版器（根号/分式/大括号/上下标）
  ocr_client.py           # 可选：外部 OCR 接口（GUI 不依赖，可不用）
fonts/                    # 手写字体（GUI 里可切换 9 种中文字体）
  XinYeNianTi.ttf         # 默认行书
  QingYeHand.ttf          # 清秀
  HuaYangHand.ttf         # 圆润
  ShenYunKai.ttf          # 楷书
  LXGWManHei.ttf          # 黑体 / 缺字回退字体
  HWKalam.ttf             # 手写英文字体（mathtext 用）
  LXGWWenKai.ttf / YouZaiHand.ttf / YunYan.ttf / ZhiMangXing.ttf  # 备选字体
references/
  内容格式.md              # spec 详细格式
  规则与自检.md            # 渲染后必须检查的项 + 踩坑记录
examples/
  prob_4_4.py             # 完整示例（概率论习题解答）
  公式速记_模板.py          # 20 条高数/模电公式速记 spec 模板
```

## 核心规则（都是踩坑换来的）

1. **清晰第一**：不加高斯模糊、不做逐字旋转插值——会把字弄糊弄抖。
2. **同一支笔**：固定墨色，符号不额外放大/加深，汉字线宽不能比公式粗。
3. **同字不同形**：低频位移场 + 轻微缩放，不旋转；幅度大了会"发抖"。
4. **逐字符渲染**：含符号的文字绝不能整串 `draw.text`。
5. **符号垂直对齐分四类**：度分秒贴数字右上 / `= − + ≈ / ( )` 对齐数字中线 / 希腊字母按基线 / `一二三` 按视觉中线。
6. **公式结构手绘**：根号/分数线/大括号不要用 mathtext 原生的。
7. **希腊字母不要交给 mathtext**：Kalam 缺这些字形，会悄悄回退到 Computer Modern 印刷衬线体。`hw_formula._GREEK` 表里已映射到新叶念体字形。
8. **公式命令后必须留空格**：`\leq X` 写成 `\leqX` 会报 `Unknown symbol`。

详见 `references/规则与自检.md`。

## 已知不足

- "真正的真人笔迹质感"只有本人写才有；本项目做到的是**清晰、自然、不机械**，不是伪造。
- 纸张是纯色暖白，不做旧、不加暗角。
- 复杂公式（矩阵、积分号、多行对齐）未覆盖，`hw_formula.py` 支持 `\frac \sqrt _ ^ \sum \lim \prod \int \left \right`。

## 依赖

Python 3.11，`pillow` `numpy` `opencv-python` `matplotlib` `fonttools`

## License

MIT

## Windows 桌面版

运行 `python scripts/gui_entry.py`。新版采用蓝色羽毛图标，左侧是导航，中间是带行号的正文编辑区，右侧可选字体、纸张与墨色。检测到异常字符时，可在编辑器上方点「检查异常字符」查看行、列和 Unicode 编码，选择一项即可跳到正文对应位置。

- 「预览效果」使用当前设置即时生成预览，不覆盖已保存的图片。
- 支持 PNG/JPG、三档画布宽度、横线/方格/空白/点阵纸。
- 长笔记默认按 A4 比例自动分页，图片存入同名「分页」文件夹。需要单张长图时取消「长文自动分页」。预览可翻页并切到「100% 原尺寸」。
- 「批量生成」读取多个 UTF-8 TXT 文件，每个文件输出一张图。选择独立的输出目录可避免同名冲突。
- 「字体管理」可在当前会话导入 TTF、OTF、TTC 文件。EXE 内含 5 款正文字体。

Windows x64 构建：

```powershell
python -m pip install -r requirements.txt pyinstaller
.\build_exe.bat
python -m unittest discover -s tests -v
```

输出为 `dist/HandwriteNotes-v2.9.17-win-x64.exe`。打包只收录界面使用的字体和图标，并省去 OpenCV 的视频插件。旧版可从 [GitHub Releases](https://github.com/AAAsuperman/handwrite-notes/releases) 下载。
