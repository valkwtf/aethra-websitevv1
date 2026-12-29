"""Publish only the marketing site and the account UI. No credentials needed."""
import os
from pathlib import Path
from shutil import copyfile

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ("site.js", "effects.css", "mark.svg", "uk.svg", "inter.ttf", "inter.woff2",
          "OFL.txt", "og.png", "robots.txt", "sitemap.xml",
          "peaks.webp", "watchtower.webp", "islands.webp", "aurora.webp",
          "404.html", "404.css", "legal.html", "legal-ru.html", "legal.css")
ACCOUNT = ("account.html", "account.js", "account.css")
DEFAULT_ORIGIN = "https://aethra.example"


def render(text, origin):
    return text.replace("__SITE_ORIGIN__", origin.rstrip("/"))


def build(out, origin=None):
    origin = (origin or os.environ.get("SITE_ORIGIN") or DEFAULT_ORIGIN).rstrip("/")
    out.mkdir(exist_ok=True)
    allowed = {*ASSETS, *ACCOUNT, "index.html"}
    if out.is_symlink() or any(p.is_symlink() or p.name not in allowed for p in out.iterdir()):
        raise RuntimeError("Unexpected content in public/. Build in a clean checkout.")
    for name in ASSETS:
        if name in ("robots.txt", "sitemap.xml"):
            (out / name).write_text(render((ROOT / name).read_text(encoding="utf-8"), origin), encoding="utf-8")
        else:
            copyfile(ROOT / name, out / name)
    for name in ACCOUNT:
        copyfile(ROOT / "server" / name, out / name)
    html = render((ROOT / "index.html").read_text(encoding="utf-8"), origin)
    (out / "index.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    build(ROOT / "public")
