import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from PySide6.QtWidgets import QApplication
    from app.main_window import MainWindow
except ImportError as exc:
    QApplication = None
    MainWindow = None
    IMPORT_ERROR = exc
else:
    IMPORT_ERROR = None


@unittest.skipIf(QApplication is None, f"PySide6 unavailable: {IMPORT_ERROR}")
class GuiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_main_window_has_direct_and_advanced_modes(self):
        window = MainWindow()
        self.assertEqual(window.tabs.count(), 2)
        self.assertEqual(window.tabs.tabText(0), "直接写字")
        self.assertEqual(window.tabs.tabText(1), "高级 spec")
        self.assertGreaterEqual(window.profile.count(), 1)
        self.assertEqual(window.profile.currentData(), "HN01")
        window.close()


if __name__ == "__main__":
    unittest.main()
