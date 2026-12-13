# handwrite-notes

生成"真人手写风格"的学习笔记图片（中文 / 公式 / 符号）。看着舒服、清晰不假。

把文字内容渲染成一张像真人一笔一写的中性笔手写笔记 JPG。

## 快速开始

```bash
git clone https://github.com/AAAsuperman/handwrite-notes.git
cd handwrite-notes
pip install pillow numpy opencv-python matplotlib fonttools

python3.11 scripts/render_notes.py examples/prob_4_4.py out.jpg --profile HN01
```

输出 `out.jpg`，固定 seed 可复现（两次渲染 MD5 一致）。

## 字体风格配置

渲染入口支持通过 --profile 选择手写风格配置：

```bash
python3.11 scripts/render_notes.py examples/prob_4_4.py out.jpg --profile HN01 --seed 21
```

首个配置 HN01（自然学生手写）把现有引擎的低频位移、轻微缩放、行级起伏、字距和墨色变化参数集中到 profiles/HN01.json。默认参数与原引擎保持一致，避免新配置改变现有输出风格。

新增风格时复制一份 JSON 配置并使用新的 ID。字形变体选择器目前提供基础接口；原创字形资产会在后续阶段逐套制作，不把简单旋转或模糊当作字形变体。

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
scripts/
  render_notes.py         # 渲染入口（CLI）
  hw_engine.py            # 字形/纸张/逐字符排版
  hw_formula.py           # 手绘公式排版器（根号/分式/大括号/上下标）
fonts/
  XinYeNianTi.ttf         # 手写中文字体
  HWKalam.ttf             # 手写英文字体（mathtext 用，name table 已改 ASCII 名）
references/
  内容格式.md              # spec 详细格式
  规则与自检.md            # 渲染后必须检查的项 + 踩坑记录
examples/
  prob_4_4.py             # 完整示例（概率论习题解答）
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

## Windows 桌面应用（开发中）

桌面 GUI 复用现有手写渲染引擎，不另起一套公式或文字渲染逻辑。

### 安装 GUI 依赖并启动

```powershell
py -3.11 -m pip install -r requirements-gui.txt
py -3.11 -m app
```

### 当前 GUI 功能

- 直接写字：多行输入；行首 # 创建标题；空行保留段落间距。
- 公式输入：行内公式使用 $...$；独立 LaTeX 公式可直接粘贴；不匹配的 $ 会提示错误。
- 高级 spec：加载现有 .py / .json 文件，兼容原 CLI 的 LINES 格式。
- 实时预览：输入或调整设置后自动刷新，渲染放在后台线程执行。
- 生成设置：选择已安装的字体 profile、随机种子、画布宽度和换行长度。
- 项目保存：保存为 .hnote，保留正文、已加载的高级 spec 内容和生成设置。
- 导出：JPG、PNG，以及单页长图 PDF。
- 导出完成后可直接打开输出文件所在目录。

当前只有 HN01（自然学生手写）一个 profile。字体选择器会自动读取 profiles 目录中的配置；毛笔、铅笔、马克笔等字体包尚未完成。PDF 当前把整张长图放入单页 PDF，A4 自动分页属于后续版本。

### Python spec 安全提示

高级模式中的 .py 文件会执行其中的 Python 代码。只加载自己编写或信任的文件；不可信来源优先使用 JSON spec。

### Windows 打包（本地构建）

```powershell
py -3.11 -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File packaging/build_windows.ps1
```

目标输出为 dist/HandwriteNotes.exe。字体文件的嵌入和再分发授权仍需逐项核实；授权未确认前不要公开发布包含这些字体的二进制安装包。
