"""Publish only the marketing site and the account UI. No credentials needed."""
from pathlib import Path
from shutil import copyfile

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ("site.js", "effects.css", "mark.svg", "uk.svg", "inter.ttf", "OFL.txt",
          "peaks.webp", "watchtower.webp", "islands.webp", "aurora.webp",
          "plan-campfire.webp", "plan-cavern.webp", "plan-keep.webp")
ACCOUNT = ("account.html", "account.js", "account.css")


def build(out):
    out.mkdir(exist_ok=True)
    allowed = {*ASSETS, *ACCOUNT, "index.html"}
    if out.is_symlink() or any(p.is_symlink() or p.name not in allowed for p in out.iterdir()):
        raise RuntimeError("Unexpected content in public/. Build in a clean checkout.")
    for name in ASSETS:
        copyfile(ROOT / name, out / name)
    for name in ACCOUNT:
        copyfile(ROOT / "server" / name, out / name)
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    marker = '<div><b data-ru="Навигация">Explore</b>'
    if html.count(marker) != 1:
        raise RuntimeError("Account link insertion point missing in index.html")
    link = '<a href="/account" data-ru="Аккаунт">Account</a>'
    (out / "index.html").write_text(html.replace(marker, marker+link), encoding="utf-8")


if __name__ == "__main__":
    build(ROOT / "public")
