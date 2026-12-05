"""Catalog queries shared by the HTTP API and MCP tools (phase 0: no transcripts yet)."""

import sqlite3
from typing import Any

from dp.catalog.classify import SPECIAL_ID_BASE
from dp.text import fold

# Input bounds shared by the HTTP API and MCP tools (larger values overflow or are nonsense).
EPISODE_ID_MAX = 99999
SEASON_MIN, SEASON_MAX = 1, 99
YEAR_MIN, YEAR_MAX = 2000, 2100


def youtube_url(video_id: str, start_s: int = 0) -> str:
    return f"https://www.youtube.com/watch?v={video_id}" + (f"&t={start_s}s" if start_s else "")


def _episode(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["youtube_url"] = youtube_url(d["video_id"])
    return d


def get_episode(conn: sqlite3.Connection, episode_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM episodes WHERE id=? AND retired=0", (episode_id,)).fetchone()
    return _episode(row) if row else None


def search_titles(
    conn: sqlite3.Connection,
    query: str = "",
    season: int | None = None,
    year: int | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Episodes whose title contains every word of the query (diacritics-insensitive)."""
    if limit <= 0:
        return []
    words = fold(query).split()
    sql = "SELECT * FROM episodes WHERE retired=0"
    params: list[Any] = []
    if season is not None:
        sql += " AND season=?"
        params.append(season)
    if year is not None:
        sql += " AND substr(air_date, 1, 4)=?"
        params.append(str(year))
    out = []
    for row in conn.execute(sql + " ORDER BY id", params):
        title = fold(row["title"])
        if all(w in title for w in words):
            out.append(_episode(row))
            if len(out) >= limit:
                break
    return out


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def find_characters(conn: sqlite3.Connection, name: str) -> list[dict[str, Any]]:
    """Characters whose name or alias contains the query (diacritics-insensitive).

    An empty query returns the whole registry.
    """
    pattern = f"%{_like_escape(fold(name))}%"
    rows = conn.execute(
        """SELECT * FROM characters WHERE id IN (
             SELECT character_id FROM aliases WHERE alias_fold LIKE ? ESCAPE '\\')
           ORDER BY id""",
        (pattern,),
    ).fetchall()
    out = {r["id"]: {**dict(r), "aliases": []} for r in rows}
    if out:
        marks = ",".join("?" * len(out))
        for a in conn.execute(
            f"SELECT character_id, alias FROM aliases WHERE character_id IN ({marks})",
            list(out),
        ):
            out[a["character_id"]]["aliases"].append(a["alias"])
        counts = _presence_counts(conn, list(out))
        for cid, c in out.items():
            c["episodes"] = counts.get(cid, {})
    return list(out.values())


# Presence of a character in an episode (table mentions, built by `dp mentions`).
PRESENCE = ("na_ekranu", "pominje_se", "imitiran")
# Series order: regular episodes by number, specials where their air date falls.
_CHRONO = "e.air_date, e.id"


def _presence_counts(conn: sqlite3.Connection, ids: list[str]) -> dict[str, dict[str, Any]]:
    """character id -> episode count per presence, plus the first on-screen episode."""
    marks = ",".join("?" * len(ids))
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
        f"""SELECT m.character_id, m.kind, COUNT(*) n FROM mentions m
            JOIN episodes e ON e.id = m.episode_id
            WHERE m.source != 'transkript' AND e.retired = 0 AND m.character_id IN ({marks})
            GROUP BY 1, 2""",
        ids,
    ):
        out.setdefault(r["character_id"], {})[r["kind"]] = r["n"]
    for r in conn.execute(
        f"""SELECT character_id, episode_id FROM (
              SELECT m.character_id, m.episode_id,
                     ROW_NUMBER() OVER (PARTITION BY m.character_id ORDER BY {_CHRONO}) rn
              FROM mentions m JOIN episodes e ON e.id = m.episode_id
              WHERE m.kind = 'na_ekranu' AND e.retired = 0 AND m.character_id IN ({marks}))
            WHERE rn = 1""",
        ids,
    ):
        out[r["character_id"]]["first_on_screen"] = r["episode_id"]
    return out


def _mmss(ms: int) -> str:
    s = ms // 1000
    return f"{s // 60}:{s % 60:02d}"


def character_episodes(
    conn: sqlite3.Connection,
    character_id: str,
    presence: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any] | None:
    """Episodes of one character in series order, from the mentions table.

    Each episode has the presence from its description (na_ekranu, pominje_se,
    imitiran) and the moments where the transcript says the character's name, with a
    YouTube link to the first one. None if the character is not in the registry.
    """
    ch = conn.execute("SELECT id, name, kind FROM characters WHERE id=?", (character_id,))
    row = ch.fetchone()
    if row is None:
        return None
    where = "m.character_id = ? AND m.source != 'transkript' AND e.retired = 0"
    params: list[Any] = [character_id]
    if presence is not None:
        where += " AND m.kind = ?"
        params.append(presence)
    total = conn.execute(
        f"SELECT COUNT(*) FROM mentions m JOIN episodes e ON e.id = m.episode_id WHERE {where}",
        params,
    ).fetchone()[0]
    rows = conn.execute(
        f"""SELECT e.id, e.kind, e.season, e.title, e.air_date, e.video_id, m.kind presence
            FROM mentions m JOIN episodes e ON e.id = m.episode_id
            WHERE {where} ORDER BY {_CHRONO} LIMIT ? OFFSET ?""",
        [*params, max(0, limit), max(0, offset)],
    ).fetchall()
    said: dict[int, list[int]] = {}
    if rows:
        marks = ",".join("?" * len(rows))
        for r in conn.execute(
            f"""SELECT episode_id, start_ms FROM mentions
                WHERE character_id = ? AND source = 'transkript' AND episode_id IN ({marks})
                ORDER BY episode_id, start_ms""",
            [character_id, *(r["id"] for r in rows)],
        ):
            said.setdefault(r["episode_id"], []).append(r["start_ms"])
    episodes = []
    for r in rows:
        times = said.get(r["id"], [])
        episodes.append(
            {
                "episode": r["id"],
                "kind": r["kind"],
                "season": r["season"],
                "title": r["title"],
                "air_date": r["air_date"],
                "presence": r["presence"],
                "name_said": len(times),
                "name_said_at": [_mmss(t) for t in times[:5]],
                "youtube_url": youtube_url(r["video_id"], times[0] // 1000 if times else 0),
            }
        )
    return {
        "character": dict(row),
        "episodes_by_presence": _presence_counts(conn, [character_id]).get(character_id, {}),
        "total": total,
        "offset": max(0, offset),
        "episodes": episodes,
    }


def catalog_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    """Counts and hours per kind (regular episodes and specials) plus overall range."""
    by_kind = {
        r["kind"]: {"count": r["n"], "hours": round((r["s"] or 0) / 3600, 1)}
        for r in conn.execute(
            "SELECT kind, count(*) n, sum(duration_s) s FROM episodes WHERE retired=0 GROUP BY kind"
        )
    }
    row = conn.execute(
        """SELECT min(season) s0, max(season) s1, min(air_date) a, max(air_date) b,
                  min(id) e0, max(id) e1
           FROM episodes WHERE kind='episode' AND retired=0"""
    ).fetchone()
    return {
        "episodes": by_kind.get("episode", {"count": 0, "hours": 0.0}),
        "specials": by_kind.get("special", {"count": 0, "hours": 0.0}),
        "episode_numbers": [row["e0"], row["e1"]],
        "seasons": [row["s0"], row["s1"]],
        "first_air_date": row["a"],
        "last_air_date": row["b"],
        "special_ids_from": SPECIAL_ID_BASE + 1,
    }
