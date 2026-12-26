"""The phone's page in one piece. It asks nothing from anywhere else, on this network or any other."""
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "page"


def whole(token=""):
    read = lambda name: (HERE / name).read_text()
    code = read("sealed.js") + "\n" + read("page.js")
    if "</script" in code.lower():
        raise ValueError("the script would end early")
    page = read("page.html").replace("STYLE", read("page.css"), 1).replace("SCRIPT", code, 1)
    return page.encode()


def icon():
    return (HERE / "icon.png").read_bytes()
