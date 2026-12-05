import sqlite3
from pathlib import Path

import pytest

from dp.catalog.characters import load_seed, parse_seed
from dp.db import connect, migrate
from dp.search import catalog

SEED = Path(__file__).parent.parent / "series" / "drzavni-posao" / "seed" / "characters.yaml"


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    c = connect(tmp_path / "t.sqlite")
    migrate(c)
    load_seed(c, parse_seed(SEED))
    for vid, eid, kind, season, title, date, dur in [
        ("a", 1, "episode", 1, "Biti slobodan", "2012-09-26", 3600),
        ("b", 2, "episode", 1, "Košarka", "2012-10-23", 1800),
        ("s", 10001, "special", 1, "Novogodišnji specijal", "2012-12-31", 1800),
    ]:
        c.execute("INSERT INTO videos (video_id, title, raw) VALUES (?, ?, '{}')", (vid, title))
        c.execute(
            """INSERT INTO episodes (id, video_id, season, title, air_date, duration_s, kind)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (eid, vid, season, title, date, dur, kind),
        )
    c.commit()
    return c


def test_limit_zero_returns_nothing(conn: sqlite3.Connection) -> None:
    assert catalog.search_titles(conn, "", limit=0) == []
    assert catalog.search_titles(conn, "", limit=-5) == []
    assert len(catalog.search_titles(conn, "", limit=1)) == 1


def test_like_wildcards_are_literal(conn: sqlite3.Connection) -> None:
    assert catalog.find_characters(conn, "_") == []
    assert catalog.find_characters(conn, "%") == []


def test_find_characters_returns_aliases(conn: sqlite3.Connection) -> None:
    (c,) = catalog.find_characters(conn, "stevica")
    assert c["id"] == "stevica_cvarkov"
    assert set(c["aliases"]) == {"Stevica Čvarkov", "Stevica"}
    assert len(catalog.find_characters(conn, "")) == len(parse_seed(SEED))


def _mentions(conn: sqlite3.Connection) -> None:
    """Boškić stariji: mentioned in 1, on screen in the special and in 2 (said twice)."""
    conn.executemany(
        "INSERT INTO mentions (episode_id, character_id, kind, source, segment_idx, start_ms) "
        "VALUES (?, 'boskic_stariji', ?, ?, ?, ?)",
        [
            (2, "na_ekranu", "opis", None, None),
            (2, "pominje_se", "transkript", 7, 95_000),
            (2, "pominje_se", "transkript", 3, 61_500),
            (10001, "na_ekranu", "opis", None, None),
            (1, "pominje_se", "ime", None, None),
        ],
    )
    conn.commit()


def test_character_episodes_in_series_order(conn: sqlite3.Connection) -> None:
    _mentions(conn)
    res = catalog.character_episodes(conn, "boskic_stariji")
    assert res is not None
    assert res["character"]["name"] == "Boškić stariji"
    assert res["total"] == 3
    assert res["episodes_by_presence"] == {"na_ekranu": 2, "pominje_se": 1, "first_on_screen": 2}
    # The special (2012-12-31) comes after episode 2 (2012-10-23), by air date.
    assert [(e["episode"], e["presence"]) for e in res["episodes"]] == [
        (1, "pominje_se"), (2, "na_ekranu"), (10001, "na_ekranu"),
    ]  # fmt: skip
    ep2 = res["episodes"][1]
    assert ep2["name_said"] == 2 and ep2["name_said_at"] == ["1:01", "1:35"]
    assert ep2["youtube_url"].endswith("v=b&t=61s")
    assert res["episodes"][0]["youtube_url"].endswith("v=a")  # name never said: no time
    on_screen = catalog.character_episodes(conn, "boskic_stariji", "na_ekranu", limit=1, offset=1)
    assert on_screen is not None and on_screen["total"] == 2
    assert [e["episode"] for e in on_screen["episodes"]] == [10001]
    assert catalog.character_episodes(conn, "nepostojeci") is None


def test_character_counts_in_find_and_retired_hidden(conn: sqlite3.Connection) -> None:
    _mentions(conn)
    conn.execute(
        "UPDATE episodes SET retired=1, retired_video_id=video_id, video_id=NULL WHERE id=2"
    )
    conn.commit()
    (c,) = catalog.find_characters(conn, "boškić stariji")
    assert c["episodes"] == {"na_ekranu": 1, "pominje_se": 1, "first_on_screen": 10001}
    res = catalog.character_episodes(conn, "boskic_stariji")
    assert res is not None and [e["episode"] for e in res["episodes"]] == [1, 10001]
    (none,) = catalog.find_characters(conn, "stevica")
    assert none["episodes"] == {}


def test_summary_separates_specials(conn: sqlite3.Connection) -> None:
    s = catalog.catalog_summary(conn)
    assert s["episodes"] == {"count": 2, "hours": 1.5}
    assert s["specials"] == {"count": 1, "hours": 0.5}
    assert s["episode_numbers"] == [1, 2]
    assert s["special_ids_from"] == 10001


def test_retired_rows_are_hidden(conn: sqlite3.Connection) -> None:
    conn.execute(
        "UPDATE episodes SET retired=1, retired_video_id=video_id, video_id=NULL WHERE id=2"
    )
    conn.commit()
    assert [e["id"] for e in catalog.search_titles(conn, "")] == [1, 10001]
    assert catalog.search_titles(conn, "košarka") == []
    assert catalog.get_episode(conn, 2) is None
    assert catalog.get_episode(conn, 1) is not None
    s = catalog.catalog_summary(conn)
    assert s["episodes"] == {"count": 1, "hours": 1.0}
    assert s["episode_numbers"] == [1, 1]
