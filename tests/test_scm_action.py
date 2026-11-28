import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import scm_action


class TestSlopCodeMonitorAction(unittest.TestCase):
    def test_clean_code_scores_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text('[project]\ndependencies = ["requests>=2.31"]\n', encoding="utf-8")
            (root / "app.py").write_text(
                "import json\nimport requests\n\ndef fetch_status(url: str) -> int:\n    return len(url)\n",
                encoding="utf-8",
            )
            res = scm_action.scan_directory(root)
            self.assertEqual(res["findings_count"], 0)
            self.assertEqual(res["score"], 0.0)
            self.assertEqual(res["band"], "low")

    def test_detects_silent_except_deep_nesting_and_undeclared_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.txt").write_text("httpx==0.27.0\n", encoding="utf-8")
            bad_code = """import phantom_hallucinated_pkg

def deeply_nested(x):
    if x > 0:
        if x > 1:
            if x > 2:
                if x > 3:
                    if x > 4:
                        if x > 5:
                            return x
    try:
        return 1 / x
    except Exception:
        pass
"""
            (root / "risky.py").write_text(bad_code, encoding="utf-8")
            res = scm_action.scan_directory(root)
            kinds = {f["kind"] for f in res["findings"]}
            self.assertIn("silent_broad_except", kinds)
            self.assertIn("deep_nesting", kinds)
            self.assertIn("undeclared_import", kinds)
            self.assertGreater(res["score"], 0.0)


if __name__ == "__main__":
    unittest.main()
