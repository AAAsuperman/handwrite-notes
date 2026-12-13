# -*- coding: utf-8 -*-
"""PySide6 desktop UI. Start with: python -m app."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSpinBox, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from app.document import create_project, load_project, parse_direct_text, save_project
from app.render_service import available_profiles, load_spec_file, render_lines


class WorkerSignals(QObject):
    done = Signal(int, str, int, int, str)
    failed = Signal(int, str, str)


class RenderWorker(QRunnable):
    def __init__(self, job_id, lines, path, options, purpose):
        super().__init__()
        self.job_id, self.lines, self.path = job_id, list(lines), str(path)
        self.options, self.purpose = dict(options), purpose
        self.signals = WorkerSignals()

    def run(self):
        try:
            size = render_lines(self.lines, self.path, **self.options)
            self.signals.done.emit(self.job_id, self.path, size[0], size[1], self.purpose)
        except Exception as exc:
            self.signals.failed.emit(self.job_id, str(exc), self.purpose)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Handwrite Notes")
        self.resize(1320, 840)
        self.setMinimumSize(980, 640)
        self.pool = QThreadPool.globalInstance()
        self.tasks = []
        self.job_id = 0
        self.latest_preview = 0
        self.preview_path = None
        self.last_export = None
        self.project_path = None
        self.advanced_lines = None

        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(700)
        self.preview_timer.timeout.connect(self.preview)

        self._build()
        self._wire()
        self.statusBar().showMessage("就绪 · 输入内容后自动预览")
        QTimer.singleShot(400, self.preview)

    def _build(self):
        menu = self.menuBar().addMenu("文件")
        for label, slot in [
            ("新建", self.new_project), ("打开项目…", self.open_project),
            ("保存项目", self.save_project), ("另存为…", self.save_project_as),
            ("导出笔记…", self.export_note),
        ]:
            action = QAction(label, self)
            action.triggered.connect(slot)
            menu.addAction(action)
        menu.addSeparator()
        exit_action = QAction("退出", self)
        exit_action.triggered.connect(self.close)
        menu.addAction(exit_action)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(12)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("Handwrite Notes")
        title.setObjectName("appTitle")
        subtitle = QLabel("自然手写笔记 · 数学公式 · 多风格输出")
        subtitle.setObjectName("muted")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch()
        self.new_btn = QPushButton("新建")
        self.open_btn = QPushButton("打开项目")
        self.save_btn = QPushButton("保存项目")
        self.export_btn = QPushButton("导出笔记")
        self.export_btn.setObjectName("primary")
        for button in (self.new_btn, self.open_btn, self.save_btn, self.export_btn):
            header.addWidget(button)
        layout.addLayout(header)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 8, 0)
        self.tabs = QTabWidget()

        direct = QWidget()
        direct_layout = QVBoxLayout(direct)
        help_label = QLabel(
            "每行一段；# 开头为标题；空行保留段落间距。"
            "行内公式用 $...$，独立 LaTeX 公式可直接粘贴。"
        )
        help_label.setWordWrap(True)
        help_label.setObjectName("muted")
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(
            "# 我的手写笔记\n今天复习概率论。\n"
            "由定义可得 $E(X)=\\frac{7}{2}$。\n"
            "$\\lim_{n\\to\\infty}P(X_n)=1$"
        )
        self.editor.setPlainText(
            "# 概率论学习笔记\n"
            "设随机变量 X 的概率密度函数为：\n"
            "$f(x)=\\frac{1}{\\sqrt{2\\pi}\\sigma}"
            "e^{-\\frac{(x-\\mu)^2}{2\\sigma^2}}$\n"
            "则数学期望为 $E(X)=\\mu$。\n\n"
            "由定义可得：\n"
            "\\lim_{n\\to\\infty}P(|X_n-a|<\\varepsilon)=1"
        )
        direct_layout.addWidget(help_label)
        direct_layout.addWidget(self.editor, 1)
        self.tabs.addTab(direct, "直接写字")

        advanced = QWidget()
        advanced_layout = QVBoxLayout(advanced)
        warning = QLabel(
            "高级模式支持 .py / .json spec。加载 Python 文件会执行其中代码，"
            "请只打开自己编写或信任的文件。"
        )
        warning.setWordWrap(True)
        warning.setObjectName("muted")
        row = QHBoxLayout()
        self.spec_path = QLineEdit()
        self.spec_path.setPlaceholderText("选择 .py 或 .json spec 文件")
        self.spec_browse = QPushButton("浏览…")
        row.addWidget(self.spec_path, 1)
        row.addWidget(self.spec_browse)
        actions = QHBoxLayout()
        self.spec_load = QPushButton("加载 spec")
        self.spec_example = QPushButton("使用概率论示例")
        actions.addWidget(self.spec_load)
        actions.addWidget(self.spec_example)
        actions.addStretch()
        self.spec_status = QLabel("尚未加载 spec")
        self.spec_status.setObjectName("muted")
        advanced_layout.addWidget(warning)
        advanced_layout.addLayout(row)
        advanced_layout.addLayout(actions)
        advanced_layout.addWidget(self.spec_status)
        advanced_layout.addStretch()
        self.tabs.addTab(advanced, "高级 spec")
        left_layout.addWidget(self.tabs, 1)

        settings = QGroupBox("生成设置")
        form = QFormLayout(settings)
        form.setContentsMargins(12, 14, 12, 12)
        self.profile = QComboBox()
        for profile_id, name in available_profiles():
            self.profile.addItem(f"{name} · {profile_id}", profile_id)
        form.addRow("手写风格", self.profile)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2_147_483_647)
        self.seed.setValue(21)
        form.addRow("随机种子", self.seed)
        self.page_width = QSpinBox()
        self.page_width.setRange(600, 5000)
        self.page_width.setSingleStep(50)
        self.page_width.setValue(1650)
        form.addRow("画布宽度", self.page_width)
        self.wrap = QSpinBox()
        self.wrap.setRange(8, 120)
        self.wrap.setValue(26)
        form.addRow("文字换行", self.wrap)
        self.format = QComboBox()
        self.format.addItems(["JPG", "PNG", "PDF"])
        form.addRow("导出格式", self.format)
        left_layout.addWidget(settings)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        preview_header = QHBoxLayout()
        preview_title = QLabel("实时预览")
        preview_title.setObjectName("sectionTitle")
        self.preview_info = QLabel("等待生成")
        self.preview_info.setObjectName("muted")
        preview_header.addWidget(preview_title)
        preview_header.addStretch()
        preview_header.addWidget(self.preview_info)
        right_layout.addLayout(preview_header)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.canvas = QLabel("输入内容后将在这里显示预览")
        self.canvas.setAlignment(Qt.AlignCenter)
        self.canvas.setMinimumSize(340, 460)
        self.canvas.setObjectName("preview")
        self.scroll.setWidget(self.canvas)
        right_layout.addWidget(self.scroll, 1)
        bottom = QHBoxLayout()
        self.preview_btn = QPushButton("重新生成预览")
        self.open_output_btn = QPushButton("打开输出位置")
        self.open_output_btn.setEnabled(False)
        bottom.addWidget(self.preview_btn)
        bottom.addStretch()
        bottom.addWidget(self.open_output_btn)
        right_layout.addLayout(bottom)
        splitter.addWidget(right)
        splitter.setSizes([620, 680])
        layout.addWidget(splitter, 1)
        self.setCentralWidget(central)

    def _wire(self):
        self.new_btn.clicked.connect(self.new_project)
        self.open_btn.clicked.connect(self.open_project)
        self.save_btn.clicked.connect(self.save_project)
        self.export_btn.clicked.connect(self.export_note)
        self.preview_btn.clicked.connect(self.preview)
        self.open_output_btn.clicked.connect(self.open_output_location)
        self.spec_browse.clicked.connect(self.browse_spec)
        self.spec_load.clicked.connect(self.load_spec)
        self.spec_example.clicked.connect(self.load_example)
        self.editor.textChanged.connect(self.schedule_preview)
        self.tabs.currentChanged.connect(self.schedule_preview)
        for widget in (self.profile, self.seed, self.page_width, self.wrap):
            if isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(self.schedule_preview)
            else:
                widget.valueChanged.connect(self.schedule_preview)

    def _options(self):
        return {
            "profile_id": self.profile.currentData() or "HN01",
            "seed": self.seed.value(),
            "page_width": self.page_width.value(),
            "wrap_chars": self.wrap.value(),
        }

    def _lines(self):
        if self.tabs.currentIndex() == 0:
            return parse_direct_text(self.editor.toPlainText())
        if self.advanced_lines is not None:
            return list(self.advanced_lines)
        if self.spec_path.text().strip():
            self.advanced_lines = load_spec_file(self.spec_path.text().strip())
            return list(self.advanced_lines)
        raise ValueError("请先选择并加载 .py 或 .json spec 文件")

    def schedule_preview(self, *_):
        self.preview_timer.start()

    def _run(self, lines, path, purpose):
        self.job_id += 1
        task = RenderWorker(self.job_id, lines, path, self._options(), purpose)
        self.tasks.append(task)
        task.signals.done.connect(self._render_done)
        task.signals.failed.connect(self._render_failed)
        self.pool.start(task)
        return self.job_id

    def preview(self):
        try:
            lines = self._lines()
        except Exception as exc:
            self.preview_info.setText("等待有效内容")
            if not self.editor.toPlainText().strip() and self.tabs.currentIndex() == 0:
                self.canvas.setText("输入内容后将在这里显示预览")
            else:
                self.statusBar().showMessage(str(exc), 5000)
            return
        path = Path(tempfile.gettempdir()) / f"hn-preview-{self.job_id + 1}.jpg"
        self.latest_preview = self._run(lines, path, "preview")
        self.preview_info.setText("正在生成…")

    def _render_done(self, job_id, path, width, height, purpose):
        self.tasks = [task for task in self.tasks if task.job_id != job_id]
        if purpose == "preview":
            if job_id != self.latest_preview:
                try:
                    os.remove(path)
                except OSError:
                    pass
                return
            old = self.preview_path
            self.preview_path = path
            pixmap = QPixmap(path)
            if not pixmap.isNull():
                self._show_pixmap(pixmap)
            self.preview_info.setText(f"{width} × {height}")
            if old and old != path:
                try:
                    os.remove(old)
                except OSError:
                    pass
            self.statusBar().showMessage("预览已更新", 2500)
        else:
            self.last_export = path
            self.open_output_btn.setEnabled(True)
            self.statusBar().showMessage(f"已导出：{path}", 8000)
            QMessageBox.information(
                self, "导出完成",
                f"已保存到：\n{path}\n\n图片尺寸：{width} × {height}"
            )

    def _render_failed(self, job_id, message, purpose):
        self.tasks = [task for task in self.tasks if task.job_id != job_id]
        if purpose == "preview":
            if job_id == self.latest_preview:
                self.preview_info.setText("预览失败")
                self.statusBar().showMessage(message, 6000)
        else:
            QMessageBox.warning(self, "生成失败", message)

    def _show_pixmap(self, pixmap=None):
        pixmap = pixmap or QPixmap(self.preview_path or "")
        if pixmap.isNull():
            return
        width = max(300, self.scroll.viewport().width() - 24)
        scaled = pixmap.scaledToWidth(width, Qt.SmoothTransformation)
        self.canvas.setPixmap(scaled)
        self.canvas.resize(scaled.size())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.preview_path:
            self._show_pixmap()

    def browse_spec(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 spec 文件", "", "Spec 文件 (*.py *.json)"
        )
        if path:
            self.spec_path.setText(path)
            self.load_spec()

    def load_spec(self):
        path = self.spec_path.text().strip()
        if not path:
            QMessageBox.information(self, "选择文件", "请先选择 spec 文件。")
            return
        if Path(path).suffix.lower() == ".py":
            answer = QMessageBox.warning(
                self, "Python 文件安全提示",
                ".py 文件会执行其中的代码。只打开自己编写或信任的文件。是否继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        try:
            self.advanced_lines = load_spec_file(path)
            self.spec_status.setText(f"已加载 {len(self.advanced_lines)} 行：{Path(path).name}")
            self.tabs.setCurrentIndex(1)
            self.schedule_preview()
        except Exception as exc:
            QMessageBox.warning(self, "加载失败", str(exc))

    def load_example(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "prob_4_4.py"
        if not path.is_file():
            QMessageBox.warning(self, "示例不存在", str(path))
            return
        self.spec_path.setText(str(path))
        self.load_spec()

    def export_note(self):
        try:
            lines = self._lines()
        except Exception as exc:
            QMessageBox.warning(self, "内容无效", str(exc))
            return
        fmt = self.format.currentText().lower()
        filters = {
            "jpg": "JPEG 图片 (*.jpg)",
            "png": "PNG 图片 (*.png)",
            "pdf": "PDF 文档 (*.pdf)",
        }
        path, _ = QFileDialog.getSaveFileName(
            self, "导出笔记", f"手写笔记.{fmt}", filters[fmt]
        )
        if not path:
            return
        if not Path(path).suffix:
            path += "." + fmt
        if Path(path).suffix.lower().lstrip(".") != fmt:
            QMessageBox.warning(self, "格式不匹配", f"当前选择的格式是 {fmt.upper()}。")
            return
        self.statusBar().showMessage("正在导出…")
        self._run(lines, path, "export")

    def _project_data(self):
        mode = "direct" if self.tabs.currentIndex() == 0 else "advanced"
        current_advanced = self._lines() if mode == "advanced" else self.advanced_lines
        return create_project(
            mode=mode,
            direct_text=self.editor.toPlainText(),
            advanced_lines=current_advanced,
            profile_id=self.profile.currentData() or "HN01",
            seed=self.seed.value(),
            page_width=self.page_width.value(),
            wrap_chars=self.wrap.value(),
            output_format=self.format.currentText(),
        )

    def save_project(self):
        if not self.project_path:
            return self.save_project_as()
        try:
            save_project(self.project_path, self._project_data())
            self.statusBar().showMessage(f"项目已保存：{self.project_path}", 5000)
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", str(exc))

    def save_project_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "保存项目", "我的笔记.hnote", "Handwrite Notes (*.hnote)"
        )
        if not path:
            return
        if not Path(path).suffix:
            path += ".hnote"
        self.project_path = path
        self.save_project()

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "打开项目", "", "Handwrite Notes (*.hnote)"
        )
        if not path:
            return
        try:
            data = load_project(path)
            self.editor.setPlainText(data["direct_text"])
            self.advanced_lines = [(kind, text) for kind, text in data["advanced_lines"]] or None
            self.profile.setCurrentIndex(max(0, self.profile.findData(data["profile_id"])))
            self.seed.setValue(data["seed"])
            self.page_width.setValue(data["page_width"])
            self.wrap.setValue(data["wrap_chars"])
            index = self.format.findText(data["output_format"])
            if index >= 0:
                self.format.setCurrentIndex(index)
            self.tabs.setCurrentIndex(0 if data["mode"] == "direct" else 1)
            self.project_path = path
            self.schedule_preview()
        except Exception as exc:
            QMessageBox.warning(self, "打开失败", str(exc))

    def new_project(self):
        self.editor.clear()
        self.advanced_lines = None
        self.spec_path.clear()
        self.spec_status.setText("尚未加载 spec")
        self.tabs.setCurrentIndex(0)
        self.project_path = None
        self.schedule_preview()

    def open_output_location(self):
        if self.last_export:
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(Path(self.last_export).resolve().parent))
            )

    def closeEvent(self, event):
        if self.preview_path:
            try:
                os.remove(self.preview_path)
            except OSError:
                pass
        super().closeEvent(event)
