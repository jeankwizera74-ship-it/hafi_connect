"""English is the source text. rw.tsv holds "English<TAB>Kinyarwanda", one per line."""
import os

from flask import request, session

LANGUAGES = ("en", "rw")


def _load():
    path = os.path.join(os.path.dirname(__file__), "rw.tsv")
    with open(path, encoding="utf-8") as handle:
        return dict(line.rstrip("\n").split("\t", 1) for line in handle if "\t" in line)


RW = _load()


def current_language():
    lang = session.get("lang") or request.cookies.get("lang")
    return lang if lang in LANGUAGES else "en"


def t(text):
    return RW.get(text, text) if current_language() == "rw" else text


def init_app(app):
    app.jinja_env.globals["t"] = t
    app.context_processor(lambda: {"lang": current_language()})
