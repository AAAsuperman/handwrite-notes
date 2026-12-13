import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.document import create_project, load_project, parse_direct_text, save_project, validate_lines


class DirectTextParserTests(unittest.TestCase):
    def test_heading_plain_text_and_gap(self):
        self.assertEqual(
            parse_direct_text("# 标题\n第一行\n\n第二行"),
            [("h", "标题"), ("t", "第一行"), ("gap", ""), ("t", "第二行")],
        )

    def test_standalone_dollar_formula(self):
        self.assertEqual(parse_direct_text("$E=mc^2$"), [("f", "$E=mc^2$")])

    def test_double_dollar_display_formula(self):
        self.assertEqual(parse_direct_text("$$x^2+y^2$$"), [("f", "$x^2+y^2$")])

    def test_inline_formula(self):
        self.assertEqual(
            parse_direct_text("由定义可得 $E(X)=\\frac{7}{2}$。"),
            [("m", "由定义可得 $E(X)=\\frac{7}{2}$。")],
        )

    def test_standalone_latex_without_dollar_delimiters(self):
        self.assertEqual(
            parse_direct_text(r"\lim_{n\to\infty}P(X_n)=1"),
            [("f", r"$\lim_{n\to\infty}P(X_n)=1$")],
        )

    def test_latex_after_chinese_prefix(self):
        self.assertEqual(
            parse_direct_text(r"因此：\frac{a}{b}"),
            [("m", r"因此： $\frac{a}{b}$")],
        )

    def test_matrix_environment_has_clear_diagnostic(self):
        with self.assertRaisesRegex(ValueError, "暂不支持的 LaTeX 环境：pmatrix"):
            parse_direct_text(r"\begin{pmatrix}a&b\\c&d\end{pmatrix}")

    def test_unmatched_dollar_is_reported(self):
        with self.assertRaisesRegex(ValueError, r"\$ 数量不匹配"):
            parse_direct_text("公式 $x^2")

    def test_consecutive_blank_lines_are_collapsed(self):
        self.assertEqual(
            parse_direct_text("第一行\n\n\n第二行"),
            [("t", "第一行"), ("gap", ""), ("t", "第二行")],
        )

    def test_empty_document_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "笔记内容为空"):
            parse_direct_text(" \n\n")


class ProjectFileTests(unittest.TestCase):
    def test_project_round_trip(self):
        project = create_project(
            mode="direct",
            direct_text="# 标题\n$x^2$",
            profile_id="HN01",
            seed=99,
            page_width=1800,
            wrap_chars=30,
            output_format="PNG",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.hnote"
            save_project(path, project)
            loaded = load_project(path)
        self.assertEqual(loaded, project)

    def test_advanced_lines_are_preserved(self):
        project = create_project(
            mode="advanced",
            direct_text="",
            advanced_lines=[("h", "标题"), ("f", "$x^2$")],
        )
        self.assertEqual(project["advanced_lines"], [["h", "标题"], ["f", "$x^2$"]])

    def test_invalid_line_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_lines([("unknown", "text")])

    def test_project_schema_version_is_checked(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "bad.hnote"
            path.write_text('{"schema_version": 999}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "不支持"):
                load_project(path)


if __name__ == "__main__":
    unittest.main()
