import json
from pathlib import Path
import subprocess
import sys

SCRIPT = Path(__file__).resolve().parents[2] / "skills/deep-review/scripts/diff_line_resolver.py"


def run(patch, *args):
    return subprocess.check_output([sys.executable, SCRIPT, *args], input=patch, text=True)


def test_eof_marker():
    patch = "+++ b/a\n@@ -1 +1 @@\n-old\n\\ No newline at end of file\n+new\n"
    assert run(patch) == "a:1\n"


def test_context_and_multiple_hunks():
    patch = "+++ b/a\n@@ -2,2 +2,3 @@\n a\n+++ b/fake\n b\n@@ -8 +9 @@\n-x\n+y\n"
    assert run(patch) == "a:3\na:9\n"
    assert run(patch, "--include-context") == "a:2\na:3\na:4\na:9\n"


def test_rename_and_deletion():
    patch = ("--- a/old\n+++ b/new b/a file\t\n@@ -1 +1 @@\n-x\n+y\n"
             "--- a/gone\n+++ /dev/null\n@@ -1 +0,0 @@\n-z\n"
             "--- /dev/null\n+++ b/next\n@@ -0,0 +1 @@\n+n\n")
    assert run(patch) == "new b/a file:1\nnext:1\n"


def test_quoted_utf8_and_json():
    patch = r'+++ "b/caf\303\251 \"a\""' + "\n@@ -0,0 +1 @@\n+x\n"
    assert json.loads(run(patch, "--format", "json")) == [{"path": 'café "a"', "line": 1}]
