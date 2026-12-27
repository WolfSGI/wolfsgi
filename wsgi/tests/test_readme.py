import re
from pathlib import Path
from webtest import TestApp


README = Path(__file__).parents[1] / "README.md"
# The one of the repository.
MAIN_README = Path(__file__).parents[2] / "README.md"


def run(readme):
    blocks = re.findall(
        r"^```python\n(.*?)^```", readme.read_text(), re.M | re.S)
    assert blocks
    namespace = {"__name__": "readme"}
    exec("\n".join(blocks), namespace)
    return TestApp(namespace["app"])


def test_main_readme():
    answer = run(MAIN_README).get("/hello/you")
    assert answer.text == '{"hello":"you"}'


def test_readme(tmp_path, monkeypatch):
    # It writes its mails in the current folder.
    monkeypatch.chdir(tmp_path)
    client = run(README)
    assert client.get("/hello/you").text == "Hello you"
    # What comes from the URL is not HTML.
    assert client.get("/hello/%3Cb%3E").text == "Hello &lt;b&gt;"
    answer = client.get("/unknown", status=404)
    assert answer.text == "<h1>There is nothing here.</h1>"
    answer = client.get("/buy/tea", status=409)
    assert answer.text == "There is no tea left."
    assert answer.content_type == "text/plain"
    client.post("/contact", status=303)
    assert len(list((tmp_path / "mails" / "new").iterdir())) == 1
