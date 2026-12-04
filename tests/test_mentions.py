import json
import sqlite3
from pathlib import Path

from dp import mentions
from dp.db import connect, migrate
from dp.enrich.prompt import PROMPT_VERSION
from dp.text import fold


def _db(tmp_path: Path) -> sqlite3.Connection:
    conn = connect(tmp_path / "t.sqlite")
    migrate(conn)
    chars = {
        "torbica": ("Dragan Torbica", ["Torbica", "Dragan"]),
        "graor": ("Graor", ["petao Graor"]),
        "debeli_sava": ("Debeli Sava", ["Sava"]),
        "milan_torbica": ("Milan Torbica", ["Milan"]),
        "miki_stupar": ("Milan Stupar", ["Milan"]),  # shares an alias
    }
    for cid, (name, aliases) in chars.items():
        conn.execute(
            "INSERT INTO characters (id, name, kind) VALUES (?, ?, 'na_ekranu')", (cid, name)
        )
        conn.executemany(
            "INSERT INTO aliases (character_id, alias, alias_fold) VALUES (?, ?, ?)",
            [(cid, a, fold(a)) for a in aliases],
        )
    return conn


def _episode(conn: sqlite3.Connection, eid: int, data: dict, lines: list[str]) -> None:
    vid = f"v{eid}"
    conn.execute("INSERT INTO videos (video_id, title, raw) VALUES (?, 't', '{}')", (vid,))
    conn.execute("INSERT INTO episodes (id, video_id, title) VALUES (?, ?, 't')", (eid, vid))
    conn.execute(
        "INSERT INTO enrichment (episode_id, model, prompt_version, status, data, video_id) "
        "VALUES (?, 'sonnet', ?, 'done', ?, ?)",
        (eid, PROMPT_VERSION, json.dumps(data), vid),
    )
    conn.executemany(
        "INSERT INTO segments (episode_id, idx, start_ms, end_ms, text, text_latin, text_fold) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(eid, i, i * 1000, i * 1000 + 900, t, t, fold(t)) for i, t in enumerate(lines)],
    )


def test_mentions_from_description_unknown_names_and_transcript(tmp_path: Path) -> None:
    conn = _db(tmp_path)
    _episode(
        conn,
        1,
        {
            "characters": [
                {"id": "torbica", "presence": "na_ekranu"},
                {"id": "milan_torbica", "presence": "pominje_se"},
                {"id": "nepostojeci", "presence": "na_ekranu"},  # not in the registry
            ],
            "unknown_names": ["Graor (petao)", "Milan"],  # Milan: two characters, skipped
        },
        [
            "Torbice, gde ti je petao Graor?",
            "Milan je opet svirao.",
            "Prešli smo Savu, sav sam mokar.",  # Debeli Sava is not in this episode
        ],
    )
    res = mentions.build(conn, ("sonnet",))
    rows = {
        tuple(r)
        for r in conn.execute(
            "SELECT character_id, kind, source, segment_idx FROM mentions ORDER BY 1, 4"
        )
    }
    assert rows == {
        ("torbica", "na_ekranu", "opis", None),
        ("milan_torbica", "pominje_se", "opis", None),
        ("graor", "pominje_se", "ime", None),
        ("graor", "pominje_se", "transkript", 0),
        ("torbica", "pominje_se", "transkript", 0),  # "Torbice": a case form of Torbica
        ("milan_torbica", "pominje_se", "transkript", 1),  # Milan of this episode only
    }
    assert res["characters_without"] == ["debeli_sava", "miki_stupar"]
    # Case forms, and a changed final vowel needs a letter after it.
    pattern = mentions._pattern(["sava", "milan"])
    assert [m.group(0) for m in pattern.finditer("savu sav save milana milan milanovi")] == [
        "savu", "save", "milana", "milan", "milanovi",
    ]  # fmt: skip
    # Rebuilt from scratch: running again gives the same rows.
    mentions.build(conn, ("sonnet",))
    assert conn.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == len(rows)
