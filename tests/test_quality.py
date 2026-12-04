import json
import sqlite3
from pathlib import Path

from dp import quality
from dp.db import connect, migrate
from dp.enrich.prompt import PROMPT_VERSION


def _db(tmp_path: Path) -> sqlite3.Connection:
    conn = connect(tmp_path / "t.sqlite")
    migrate(conn)
    # A registry of its own: the real seed grows as the owner adds names from this report.
    conn.execute("INSERT INTO characters (id, name, kind) VALUES ('boskic', 'Boškić', 'glavni')")
    conn.execute(
        "INSERT INTO aliases (character_id, alias, alias_fold) "
        "VALUES ('boskic', 'Boškić', 'boskic')"
    )
    return conn


def _episode(conn: sqlite3.Connection, eid: int, data: dict, text: str = "x" * 100) -> None:
    vid = f"v{eid}"
    conn.execute("INSERT INTO videos (video_id, title, raw) VALUES (?, 't', '{}')", (vid,))
    conn.execute(
        "INSERT INTO episodes (id, video_id, title, duration_s) VALUES (?, ?, ?, 60)",
        (eid, vid, f"E{eid}"),
    )
    conn.execute(
        "INSERT INTO enrichment (episode_id, model, prompt_version, status, data, video_id) "
        "VALUES (?, 'sonnet', ?, 'done', ?, ?)",
        (eid, PROMPT_VERSION, json.dumps(data), vid),
    )
    conn.execute(
        "INSERT INTO segments (episode_id, idx, start_ms, end_ms, text, text_latin, text_fold) "
        "VALUES (?, 0, 0, 1000, ?, ?, ?)",
        (eid, text, text, text),
    )


def test_unknown_names_are_grouped_and_matched_with_the_registry(tmp_path: Path) -> None:
    conn = _db(tmp_path)
    first = {
        "unknown_names": ["Slavica", "Sabina (komšinica)", "Boškić"],
        "characters": [{"id": "boskic"}, {"id": "marjanovic_placeholder"}],
    }
    _episode(conn, 1, first)
    _episode(conn, 2, {"unknown_names": ["slavica", "Sabine"]})
    _episode(conn, 3, {"unknown_names": ["Slavica"]}, text="x")  # little text
    names, bad_ids, read = quality.unknown_names(conn, ("sonnet",))
    assert read == 3
    by_key = {n.key: n for n in names}
    assert names[0].key == "slavica" and by_key["slavica"].episodes == {1, 2, 3}
    assert by_key["slavica"].variants == {"Slavica": 2, "slavica": 1}
    assert by_key["sabina"].close_unknown == ["sabine"]  # spelling variants side by side
    assert by_key["boskic"].registry == "boskic"  # the model missed a known character
    assert bad_ids == {"marjanovic_placeholder": 1}

    flags = quality.text_flags(conn, noted=set())
    assert [e for e, _, _ in flags.low_text] == [3]
    assert quality.text_flags(conn, noted={3}).low_text == []  # explained by the owner

    text, summary = quality.report(conn, ("sonnet",), set(), min_episodes=2)
    assert "| slavica | 3 |" in text and "| sabina |" not in text  # one episode: not shown
    assert "**već u registru: boskic**" not in text  # one episode only
    assert summary["unknown_names"] == 4 and summary["already_in_registry"] == 1
