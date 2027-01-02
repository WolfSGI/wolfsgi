"""The examples of the README, executed in order, as a single module."""
import re
from pathlib import Path


README = Path(__file__).parents[1] / "README.md"


def test_readme(tmp_path, monkeypatch):
    # It writes its templates in the current folder.
    monkeypatch.chdir(tmp_path)
    text = README.read_text()
    namespace = {"__name__": "readme"}
    for block in re.finditer(r"^```python\n(.*?)^```", text, re.M | re.S):
        # An error is shown at its line in the README.
        line = text.count("\n", 0, block.start(1))
        exec(compile("\n" * line + block[1], str(README), "exec"), namespace)
