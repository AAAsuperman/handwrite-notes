# -*- coding: utf-8 -*-
"""Application entry point: python -m app."""
from __future__ import annotations

import sys
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication
from app.main_window import MainWindow

STYLESHEET = """
QWidget { color:#202733; background:#f6f8fb; font-family:"Microsoft YaHei UI","Segoe UI",sans-serif; font-size:10pt; }
QMainWindow { background:#f6f8fb; }
QLabel#appTitle { font-size:22pt; font-weight:700; color:#172033; }
QLabel#muted { color:#697586; font-size:9pt; }
QLabel#sectionTitle { font-size:13pt; font-weight:650; color:#202a3a; }
QTabWidget::pane { border:1px solid #dce2ea; border-radius:9px; background:#fff; top:-1px; }
QTabBar::tab { padding:9px 18px; margin-right:4px; color:#647184; background:#edf1f6; border-top-left-radius:7px; border-top-right-radius:7px; }
QTabBar::tab:selected { color:#1d4ed8; background:#fff; font-weight:650; }
QPlainTextEdit,QLineEdit,QComboBox,QSpinBox { background:#fff; border:1px solid #d8dee8; border-radius:7px; padding:8px; selection-background-color:#dbeafe; }
QPlainTextEdit { font-family:"Cascadia Code","Microsoft YaHei UI",monospace; font-size:11pt; }
QPlainTextEdit:focus,QLineEdit:focus,QComboBox:focus,QSpinBox:focus { border:1px solid #6b93e8; }
QPushButton { color:#263244; background:#fff; border:1px solid #d8dee8; border-radius:7px; padding:8px 14px; }
QPushButton:hover { background:#f0f4fa; border-color:#b9c6d8; }
QPushButton#primary { color:#fff; background:#2563eb; border-color:#2563eb; font-weight:650; }
QPushButton#primary:hover { background:#1d4ed8; }
QGroupBox { background:#fff; border:1px solid #dce2ea; border-radius:9px; margin-top:10px; padding-top:9px; font-weight:650; }
QGroupBox::title { subcontrol-origin:margin; left:12px; padding:0 5px; color:#475569; }
QScrollArea#previewScroll { border:1px solid #dce2ea; border-radius:9px; background:#e9edf3; }
QLabel#preview { color:#8490a0; background:#e9edf3; padding:12px; }
QStatusBar { color:#687588; background:#f6f8fb; }
"""


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Handwrite Notes")
    app.setOrganizationName("Handwrite Notes")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(STYLESHEET)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
