# handwrite-notes

生成"真人手写风格"的学习笔记图片（中文 / 公式 / 符号）。看着舒服、清晰不假。

把文字内容渲染成一张像真人一笔一写的中性笔手写笔记 JPG。

## 快速开始

```bash
git clone https://github.com/<你的用户名>/handwrite-notes.git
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

- 「直接写字（推荐）」：文本框里直接打字/粘贴，每行一句，点「生成图片」出 JPG
- 「spec 文件（高级）」：用 `.py`/`.json` 内容清单精确控制每行排版，可一键生成模板
- 样式选项：5 种手写字体、字号、间距、纸张、墨色
- 完全离线、不联网、不注册、不要任何 API / token

中文里夹 LaTeX 命令也能正常写，例如 `⑤【高数｜麦克劳林 \ln(1+x)】`、
`设随机变量 \lambda=2 服从泊松分布`，程序会自动把命令段当公式、汉字当手写中文分别渲染。

### 打包成独立 exe

先建虚拟环境并装依赖 + `pyinstaller`，然后运行仓库根目录的 `build_exe.bat`
（或执行下面这条命令）：

```bash
pyinstaller --noconfirm --onefile --name handwrite-notes-gui --noconsole \
  --add-data "fonts;fonts" --add-data "examples;examples" \
  --hidden-import tkinter --hidden-import ttk --hidden-import fontTools.ttLib \
  scripts/gui_entry.py
```

生成的 `dist/handwrite-notes-gui.exe` 拷给别人双击即可用，免装 Python。
Windows 下 `--add-data` 用分号 `;` 分隔；Linux/macOS 用冒号 `:`。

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
fonts/                    # 手写字体（GUI 里可切换 5 种中文字体）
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
- 「纸张与背景」可导入 PNG、JPG、WebP 或 BMP 图片；选择「铺满」会裁切图片以覆盖整页，选择「完整显示」会保留整张图片并用白色补边。预览和导出使用相同设置；「清除图片」恢复纸色和纸型。背景图片按最终页面尺寸缩放，长图中细节可能被拉伸或裁切，请先预览。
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

输出为 `dist/HandwriteNotes-win-x64.exe`。打包只收录界面使用的字体和图标，并省去 OpenCV 的视频插件。旧版可从 GitHub Releases 的 `v2.0.1-gui` 下载。
# 逐字与公式笔迹变化补充

正文与公式统一字风：桌面选择的字体会传入整行公式、行内公式以及分页测量。
字母、数字、常见希腊字母和求和/积分字形优先使用所选手写字体；缺字时回退到现有手写字体。
按字体实际墨迹高度校准英数字号，保留上下标基线；公式字形缓存按字体隔离，出错后恢复字体上下文。
复杂重音、特殊命令等仍可由原 mathtext 路径处理，因此并非所有公式符号都完全同源。

修正文字字框参考线和基线混用：取消重复叠加的字号偏移，后续公式按照实际文字底边留空，分页测量使用相同规则。
像素级回归会比较标题/正文及其后 16 像素留白，防止后续高根式画进上一行。
纯中文段落若末行只剩一两个字符，会平衡最后两行；含数学和数字的段落不参与该重排。

公式流畅笔画试样：`python scripts/preview_smooth_symbols.py`。
常用运算符 `+ - = \\times \\approx \\leq \\geq \\to` 采用连续路径绘制，
用轻微端点/倾斜变化与连续笔压代替细碎像素抖动；最终公式位移幅度降至原参数的 15%（最高 0.1 像素）。
其余字母、积分及求和字形仍复用字体，不宣称已实现全部符号的逐笔手写。

整页参考试样：`python scripts/preview_reference_style.py`，分别输出行书、清秀、圆润三种已有字体，整页保持单一字体来源。相邻字的基线和字距采用有回归的连续变化，整行公式也遵循所选笔画粗细。

公式布局修复：分式完整计入分子/分母的上下边界；求和/积分上下限计入完整高度与宽度；重音命令（如 `\\bar{x}`）的参数保持为一个单元，避免提前结束外层分式。对应测试检查子元素实际绘制边界与解析参数，不能只以“导出成功”判断公式正确。

部件布局实验：`python scripts/preview_components.py`。实验按相连墨迹块独立移动与缩放，不把墨迹块误称为笔画或偏旁。该实验未接入默认桌面渲染；对比发现它仍保留同源字形观感，不能替代真正的同字多写法资源。

本轮加强：正文每次出现时分别采样宽窄、高矮、轻微倾斜与局部结构位移；
公式使用正文 55% 的结构变化强度，以保护小字和数学对齐。
逐字基线浮动保留小数到贴图时取整，修复原先浮动被 `int()` 全部截成零的问题。
仍使用同一套基础字体，尚未加入不同笔画写法的同字异形资源。

自然笔迹模式为每次出现的字形采样，而不是给同一个字缓存一张变形图片。
“一二三”现在也使用有界结构变化；窄横画、点、公式中的细竖线与小上下标
使用平滑的边缘压力变化，保留符号位置、占位尺寸和墨迹支撑区域。
复杂公式继续复用原有分式、根号、积分与求和排版及手绘结构线。
同一 Seed 可复现结果；公式缓存只保留原始字形，不缓存随机笔迹。

这些是字体轮廓的细微变化，并非重新创作每个字的笔画或新的字体字形。
细小符号优先保证辨识度，变化强度比正文低。

回归检查：`python -m unittest discover -s tests -v`。



## 字体清晰度对照（实验分支）

桌面版默认关闭「轮廓微调（实验）」，优先呈现字体原始轮廓。需要比较现有微调效果时可手动勾选。
原始轮廓模式的正文位置不再受随机种子影响；复杂公式内部仍使用既有公式引擎。

运行下列命令，生成五款已有字体的对照图（每款 clean / current 两种）及缺字报告：

```bash
python scripts/preview_font_proof.py font-proof
python -m unittest discover -s tests -v
```

请在 100% 原尺寸下检查笔画清晰度、缺字、公式结构和行距，再选择最适合的字体。
导入的字体按实际字形边界分配画布，减少负边距、宽字和高字的裁切。
正文或行内公式超过画布宽度时提示调整字号、换行或画布宽度，不再默默导出缺字图片。

对照图属于数字字体渲染，并非真实手写扫描。此分支不引入新的字体文件或未授权字库。


## 原创字形库（可选）

在桌面版「手写样式」点击「采集字形」（也可运行 `python scripts/stroke_capture.py`），输入一个汉字，在方格内用鼠标或手写笔书写，
点击「保存这个写法」。同一个字可以独立绘制多次。完成后导出 JSON。
仅录入自己创作或获得授权的字形。

桌面版「手写样式 → 导入字形库」读取 JSON，显示覆盖汉字和独立写法数量。
有字形资源的正文汉字直接绘制笔画路径，未覆盖的字继续使用当前字体；
同一行内相同汉字在有多个独立写法时不连续选用同一写法。
公式内部仍使用现有公式引擎，不受字形库影响。
字形库只在当前会话加载，点击「清除」恢复字体模式。

字库格式为 version=1，name 为名称，glyphs 为汉字到写法列表的映射。
每个写法由笔画列表组成，每笔包含 width（相对方格宽度）和 points（0–1 的二维坐标）。
资源独立于字体，不执行外部代码。本版本未内置完整的新手写字库，
也不宣称复刻真实个人笔迹；采集工具可从桌面版打开，也可独立运行。
