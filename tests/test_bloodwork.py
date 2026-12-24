"""Run with `python3 -m unittest discover tests`. Needs `blood` on the PATH."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import bloodwork  # noqa: E402

SAMPLE = HERE / "sample"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = bloodwork.main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


@contextlib.contextmanager
def project(**files):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve() / "app"
        root.mkdir()
        (root / "package.blood").write_text('Package { name: "app" }\n')
        for name, text in files.items():
            (root / f"{name}.blood").write_text(text)
        yield root


class Sample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = {p: p.read_bytes() for p in SAMPLE.glob("*.blood")}
        cls.folder = tempfile.TemporaryDirectory()
        cls.lcov, cls.badge = Path(cls.folder.name, "lcov.info"), Path(cls.folder.name, "badge.json")
        cls.code, cls.out, cls.err = run("--root", SAMPLE, "--lcov", cls.lcov, "--badge", cls.badge, "--fail-under", 99)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_misses_exactly_the_lines_marked_miss(self):
        want = {i for i, line in enumerate((SAMPLE / "shapes.blood").read_text().splitlines(), 1) if line.endswith("// miss")}
        got = {int(l[3:].split(",")[0]) for l in self.lcov.read_text().splitlines() if l.startswith("DA:") and l.endswith(",0")}
        self.assertEqual(got, want)

    def test_a_test_only_markers_break_is_a_note_and_not_a_failure(self):
        self.assertIn("simulated time only moves without markers` passes", self.err)
        self.assertIn("2 tests passed", self.err)

    def test_low_coverage_exits_with_1(self):
        self.assertEqual(self.code, 1)

    def test_badge(self):
        badge = json.loads(self.badge.read_text())
        self.assertEqual((badge["label"], badge["color"]), ("coverage", "yellow"))
        self.assertIn(f"{badge['message']}", self.out)

    def test_the_project_is_not_changed(self):
        self.assertEqual({p: p.read_bytes() for p in SAMPLE.glob("*.blood")}, self.before)


class Projects(unittest.TestCase):
    def test_a_marker_the_compiler_refuses_is_left_out(self):
        code = "namespace app\n\nfn dbg(text: str) -> u64 { text.len() }\n\npub fn size() -> u64 {\n    dbg(\"four\")\n}\n"
        with project(a=code, a_tests='namespace app\n\ntest "size is four" {\n    assert size() == 4\n}\n') as root:
            code, out, err = run("--root", root)
        self.assertEqual(code, 0, err)
        self.assertIn("2 of 2 places could not be measured", err)

    def test_functions_that_constants_call_are_left_out(self):
        code = ("namespace app\n\npub fn twice(n: u64) -> u64 {\n    double(n)\n}\n\nfn double(n: u64) -> u64 {\n    n * 2\n}\n\n"
                "const FOUR: u64 = twice(2)\n\npub fn four() -> u64 {\n    FOUR\n}\n")
        with project(a=code, a_tests='namespace app\n\ntest "four is four" {\n    assert four() == 4\n}\n') as root:
            code, out, err = run("--root", root)
        self.assertEqual(code, 0, err)
        self.assertIn("2 of 3 places could not be measured", err)
        self.assertNotIn("undercounted", err)
        self.assertIn("100.0%", out)

    def test_a_failing_test_is_reported(self):
        with project(a='namespace app\n\npub fn one() -> u64 { 1 }\n\ntest "wrong" {\n    assert one() == 2\n}\n') as root:
            code, _, err = run("--root", root)
        self.assertEqual(code, 2)
        self.assertIn("app.wrong: failed", err)

    def test_code_that_does_not_compile_is_reported(self):
        with project(a="namespace app\n\npub fn one() -> u64 { nope }\n") as root:
            code, _, err = run("--root", root)
        self.assertEqual(code, 2)
        self.assertIn("does not pass `blood check`", err)

    def test_a_folder_that_is_not_a_project(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(run("--root", folder)[0], 2)


class Units(unittest.TestCase):
    def test_strings_with_nested_strings_end_where_they_should(self):
        text = '"a ${if x { "}" } else { "\\"" }} b" rest'
        self.assertEqual(text[bloodwork.string_end(text, 0):], " rest")

    def test_percent_rounds_down(self):
        self.assertEqual(bloodwork.percent(9999, 10000), 99.9)

    def test_ranges(self):
        self.assertEqual(bloodwork.ranges({1, 2, 3, 7}), "1-3, 7")


if __name__ == "__main__":
    unittest.main()
