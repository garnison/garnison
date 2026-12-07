"""Interface bilingue : chaque texte passé à t() / tr() a sa traduction anglaise."""

import json
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web" / "src"
EN = json.loads((WEB / "locales" / "en.json").read_text(encoding="utf-8"))
CALL = re.compile(r'\b(?:t|tr)\("((?:[^"\\]|\\.)*)"')


def keys() -> dict[str, str]:
    out = {}
    for f in [*WEB.rglob("*.tsx"), *WEB.rglob("*.ts")]:
        for m in CALL.finditer(f.read_text(encoding="utf-8")):
            out[json.loads(f'"{m.group(1)}"')] = f.relative_to(WEB).as_posix()
    return out


def test_every_ui_text_has_an_english_translation():
    missing = {k: f for k, f in keys().items() if k not in EN}
    assert not missing, f"{len(missing)} texte(s) sans traduction : {missing}"


def test_translations_keep_their_placeholders():
    for fr, en in EN.items():
        assert sorted(re.findall(r"\{(\w+)\}", fr)) == sorted(re.findall(r"\{(\w+)\}", en)), fr


def test_no_unused_translation():
    unused = set(EN) - set(keys())
    assert not unused, sorted(unused)
