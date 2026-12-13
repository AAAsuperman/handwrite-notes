# 交接说明（给接手的智能体 / 维护者）

这份文档记录**当前状态、已验证的结论、还没解决的问题、以及继续改的具体入口**。
接手前先读 `SKILL.md` 和 `references/规则与自检.md`。

---

## 一、当前状态（2026-12-09）

已跑通：`examples/prob_4_4.py` → 1650×5705 的手写笔记图，seed=21 可复现（两次渲染 MD5 一致）。

三件已完成的修复：

1. **根号 / 分数线 / 大括号改成手绘**（`scripts/hw_formula.py`）
   根因：mathtext 画的是印刷体几何形状——直斜线、完美尖角、等宽细横线，线宽只有字母笔画的一半（实测 size=21 时根号横线 2px、字母竖笔 5px）。
   做法：结构自己画（根号折线一笔连写、分数线略带弧度且两端不等长、大括号按内容高度画弧线），字符仍交给 mathtext。

2. **希腊字母 / 箭头不再回退到印刷体**
   根因：`HWKalam.ttf` 缺 Σ Φ ρ λ ε → 等字形，matplotlib 悄悄回退到 **Computer Modern 印刷衬线体**（`Cmr10` / `Cmmi10` / `Cmsy10`）。印刷体混进手写笔记，一眼就假。
   做法：`hw_formula._GREEK` 映射表 → 这些符号改用新叶念体字形（和正文同一套笔形）；大写希腊字母横向收窄 0.80 避免顶到旁边。

3. **公式排版拥挤**（`_hbox` 把上下标宽度计入本体宽度、结构间 gap、分式 pad）

---

## 二、还没解决 / 用户仍不满意的点

### A. 粗细不统一（用户明确反馈"粗细太假 汉字和符号"）

**现象**：汉字（新叶念体轮廓）和公式字符（Kalam 轮廓）是两套字体，笔画粗细天然不一样。同一行里能看出"换了笔"。

**已试过、有效的方向**：
- 汉字线宽系数 `CJK_LW`（旧逐笔路线里用过），但当前字体轮廓路线没有笔宽归一化环节。
- **注意**：形态学笔宽归一化（dilate/erode）**禁止使用**——会断笔画、发虚。

**建议入口**：在 `hw_engine.char_alpha()` 里，用字体轮廓渲染后按该字实际墨迹覆盖面积做**极轻微**的粗细校正（幅度 ±8% 以内），或更简单——统一两套字体的渲染字号比例，让视觉笔画粗细接近。**先测再改**：渲染"解设第次掷骰"和 `E(X)=14,D(X)=4×35/12` 各一张，量笔画宽度像素值对比。

### B. 抖动 / 自然度（用户说"就是抖点，每次完成之后后边稍微加工一下就可以"）

**用户的意思**：整体笔画太稳、太平，缺少真人写的轻微不规整。但**不是**要逐点抖动——之前试过逐点抖动和高斯模糊，用户明确反感（"字发抖""糊"）。

**已验证有效的手段**（都是低频，不降清晰度）：
- 字符级：低频位移场（`char_alpha` 里 amp 0.42 汉字 / 0.18 ASCII）——当前已在用
- 行级：整行极轻微倾斜 `slope` + 正弦起伏（当前 `draw_line` 里 slope ±0.0012）
- 笔迹形变：整字横画右上抬（tan 5°~8°）、字略扁/略长、整体轻微倾斜 —— **当前字体轮廓路线里还没加**，只在已作废的逐笔路线里做过
- 每笔/每字墨色 0.92~1.0 深浅差

**建议入口**：在 `char_alpha()` 的位移场之后，加一层**整字仿射**（绕字中心极轻微旋转 ±1.5°、横画右上抬 ky≈0.06~0.09、sx/sy ±3%）。**不要**逐点抖动。改完用 3 倍放大图逐字检查是否"变抖"。

### C. 公式行排版仍偏"排版软件"

分数完美居中、间距均匀本身就是假的。当前已做：分子分母左右错位、分数线略歪且两端不等长、上下标位置有出入、rng 一路传下去（每个分式形状不同）。

还可以做：整条公式基线轻微上扬、公式内不同部分字号 ±2% 出入。

---

## 三、绝对不要重走的路（血泪）

| 路线 | 结果 |
|---|---|
| **骨架提取 + 逐笔重绘汉字**（skeletonize → medians → 重画） | 汉字**又丑又抖**，密集字（解、骰、性）丢笔粘连。v1~v6 六个版本全废在这。 |
| 汉字用 hanzi-writer 笔顺数据 | 那是**印刷楷体骨架**，结构太标准，怎么加抖动都是"字库感" |
| 高斯模糊 / 逐字旋转插值 / 逐点抖动 | 把字弄糊弄抖，用户明确反感 |
| 形态学笔宽归一化 | 断笔画、发虚 |
| 混用楷体 | 横细竖粗 |
| 给每个结构固定 `random.Random(0)` | 所有分式/根号形状一模一样 |
| Caveat 字体 | 缺 Σ 会画成粗黑块 |

**当前路线（字体轮廓 + 低频位移场）是对的，不要换。**

---

## 四、改代码时的固定要求

1. **可复现**：固定 `seed=21`，改完必须跑两次比对 MD5。
2. **改完必须放大 3 倍自查**，看这些：
   - 符号认不认得出（`δ` 不能画成两个断圈像 `ö`/`8`）
   - 减号是否在数字中线（按基线排会像下划线）
   - `一二三` 是否沉到字底（它们墨迹很矮，要按视觉中线）
   - `°′″` 是否糊成一团（用字体自带字形，不要手绘）
   - 汉字和公式是否像同一支笔
   - 行距是否均匀、公式有没有贴到上一行
3. **不要为了"像手写"牺牲清晰度**。用户对"假"极其敏感，但对"糊"和"抖"同样敏感。

---

## 五、用户偏好

- 用途：**自己看着舒服、能学进去**，不是交差、不是伪造笔迹。
- 反复强调过："看着假就不想学习""学不进去"。
- 语言：简体中文。回复保持简洁、直接。
- 对"假"的具体反馈历史：字发抖、符号生硬、汉字重复、度数被改坏、根号假、数学符号假、粗细不统一。

---

## 六、验证命令

```bash
# 渲染示例
python3.11 scripts/render_notes.py examples/prob_4_4.py /tmp/out.jpg

# 可复现校验
md5sum /tmp/out.jpg && python3.11 scripts/render_notes.py examples/prob_4_4.py /tmp/out.jpg && md5sum /tmp/out.jpg

# 局部放大自查（3 倍）
python3.11 -c "
from PIL import Image
im=Image.open('/tmp/out.jpg'); print(im.size)
im.crop((100,100,760,330)).resize((1980,690),Image.LANCZOS).save('/tmp/z1.png')
"

# 检查公式符号实际用的字体（防止悄悄回退到印刷体）
python3.11 -c "
import sys; sys.path.insert(0,'scripts')
import hw_engine as he
from matplotlib.font_manager import FontProperties
from matplotlib.mathtext import MathTextParser
he._init_mathtext()
p=MathTextParser('path')
for n in ['Phi','Sigma','rho','lambda','varepsilon','to','approx','leq','sum','infty']:
    w,h,d,g,r=p.parse('\$\\\\%s\$'%n,dpi=72,prop=FontProperties(size=21))
    print(n, [gg[0].postscript_name for gg in g])
"
# 期望：全部是 HWKalam。若出现 Cmr10 / Cmmi10 / Cmsy10 就是回退到印刷体了。
```


---

## 七、自然手写配置引擎进展（2026-12-13）

首个开发分支 feat/natural-writing-hn01 引入：

- profiles/HN01.json：集中管理现有自然学生手写参数，默认值沿用当前已验证参数。
- scripts/writer_profile.py：配置读取、参数校验、配置列表、稳定种子派生。
- scripts/glyph_variants.py：按字符管理字形变体选择的基础接口，避免同一字符连续使用同一变体；当前尚未附带原创变体图像资产。
- scripts/hw_engine.py：通过 profile 参数读取低频位移、缩放、墨色、行级起伏和字距配置；默认 HN01 不改变原有随机调用顺序。
- scripts/render_notes.py：增加 --profile HN01。
- tests/ 与 GitHub Actions：增加配置/变体单测及固定 seed 渲染一致性检查。

继续开发时必须遵守本文件第三、四节的禁用路线与视觉自检要求。此阶段不宣称已制作完成原创 TTF 字体，也不承诺任何 AI 检测结果。

---

## 八、上传的 EXE 参考评审与桌面 GUI MVP（2026-12-13）

### 参考 EXE 实际提供的体验

根据用户上传的 handwrite-notes-exe.zip、使用说明、示例 spec、输出图片和 EXE 文件检查：

- EXE 是 Windows x64 GUI 程序；静态字符串显示使用 PyInstaller one-file，包含 tkinter / ttk。
- 使用说明描述两个入口：直接写字（推荐）和高级 spec。
- 直接写字支持每行一段、行首 # 标题、空行、LaTeX 公式和 seed。
- 高级入口支持 .py / .json spec，随包提供概率论示例。
- 输出是 JPG 长图；说明中明确提到矩阵环境尚不支持。

### 这次桌面应用实现

- app/main.py、app/main_window.py：PySide6 双栏桌面 UI，包含直接写字 / 高级 spec 两个标签页、生成设置、实时预览区域。
- app/document.py：直接输入语法解析、LaTeX 自动识别、标题/空行处理、矩阵等当前未支持环境的明确报错，以及 .hnote 项目序列化。
- app/render_service.py：复用 Handwriter 和原 spec loader；JPG 直接输出，PNG 和单页长图 PDF 通过 Pillow 转换。
- 实时预览在 Qt 后台线程执行；输入变化经短暂 debounce 后刷新。
- 支持选择现有 profile、seed、画布宽度、换行长度；当前只注册 HN01。
- packaging/ 提供 PyInstaller spec 和 Windows 构建脚本。
- requirements-gui.txt / requirements-build.txt 将桌面依赖与核心 CLI 依赖分开。
- tests/ 增加直接输入解析、项目往返、渲染导出和 GUI offscreen smoke tests。

### 当前限制与发布门槛

- 还没有制作多套原创 TTF 字体；字体选择器目前只显示 HN01。
- 毛笔、铅笔、马克笔等真实笔触风格尚未接入。
- PDF 是单页长图，不是 A4 分页文档。
- 矩阵、cases、aligned 环境仍未实现，直接输入会给出明确提示。
- .py spec 会执行代码，GUI 已增加信任提示。
- PySide6 GUI 尚需在 Windows 10/11 实机运行验证；CI 的 offscreen smoke test 通过后也不能替代 Windows 端到端验收。
- 字体的嵌入和再分发授权未完成核验，不得在授权确认前公开发布打包 EXE。

继续开发优先级：Windows GUI 实机验证 -> A4 分页与 PDF -> 矩阵/分段/多行公式 -> 第二套原创手写字形资产 -> 毛笔/铅笔/马克笔 profile。
