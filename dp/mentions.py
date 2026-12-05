"""Who is in which episode (PLAN: table `mentions`, phase 2 point 5), without a model.

Rebuilt from scratch every run, so it follows the registry as the owner grows it:

1. opis: the description's characters list, with its presence (na_ekranu, pominje_se,
   imitiran), one row per episode.
2. ime: a name the description put in unknown_names (descriptions were made with an older
   registry) that now matches exactly one character's name or alias: "pominje_se".
3. transkript: a segment that says a name or alias of a character from 1 or 2 of the same
   episode, with its time. Only those characters: common words that are also aliases
   ("Sava" the river, "bora" a wrinkle) would otherwise flood the table.

The owner's fixes (seed/mention_fixes.yaml, source "vlasnik") win over 1 and 2: a
character the description got wrong (a flashback, a double role) or one it put in an
episode by mistake ("nema": removed, with its transcript mentions).
"""

import json
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from dp.enrich.store import index_description
from dp.quality import name_key
from dp.text import fold

KINDS = ("na_ekranu", "pominje_se", "imitiran")
MIN_ALIAS_LEN = 3
FIXES_FILE = "mention_fixes.yaml"
ABSENT = "nema"


def parse_fixes(raw: Any) -> dict[int, dict[str, str]]:
    """{episode: {character id: presence or "nema"}}; raises ValueError on a bad entry."""
    out: dict[int, dict[str, str]] = {}
    for key, chars in (raw or {}).items():
        try:
            eid = int(key)
        except (TypeError, ValueError):
            raise ValueError(f"{key!r}: the key must be an episode number") from None
        if not isinstance(chars, dict) or not chars:
            raise ValueError(f"{eid}: expected 'character_id: presence' lines")
        for cid, presence in chars.items():
            if presence not in (*KINDS, ABSENT):
                raise ValueError(
                    f"{eid} {cid}: {presence!r} is not one of {', '.join((*KINDS, ABSENT))}"
                )
            out.setdefault(eid, {})[str(cid)] = presence
    return out


def load_fixes(seed_dir: Path) -> dict[int, dict[str, str]]:
    path = seed_dir / FIXES_FILE
    if not path.exists():
        return {}
    return parse_fixes(yaml.safe_load(path.read_text(encoding="utf-8")))


def _aliases(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """Search form of every name and alias -> character ids (an alias can be shared)."""
    out: dict[str, set[str]] = {}
    for cid, name in conn.execute("SELECT id, name FROM characters"):
        out.setdefault(fold(name), set()).add(cid)
    for cid, alias in conn.execute("SELECT character_id, alias_fold FROM aliases"):
        out.setdefault(alias, set()).add(cid)
    return {k: v for k, v in out.items() if len(k) >= MIN_ALIAS_LEN}


def _alias_re(alias: str) -> str:
    """Serbian case endings: Torbica -> Torbice/Torbicu/Torbicom, Milan -> Milana/Milanu.
    A final vowel may change (then at least one letter must follow, so "Sava" does not
    match "sav"); anything else may get up to three more letters."""
    if len(alias) >= 4 and alias[-1] in "aeiou":
        return re.escape(alias[:-1]) + r"\w{1,3}"
    return re.escape(alias) + r"\w{0,3}"


def _pattern(aliases: list[str]) -> re.Pattern[str]:
    """One group per alias, in the order given (m.lastindex - 1 is its position)."""
    return re.compile(r"(?<!\w)(?:" + "|".join(f"({_alias_re(a)})" for a in aliases) + r")(?!\w)")


def episode_characters(
    data: dict[str, Any], known: set[str], aliases: dict[str, set[str]]
) -> dict[str, tuple[str, str]]:
    """character id -> (kind, source) for one description."""
    out: dict[str, tuple[str, str]] = {}
    for ch in data.get("characters") or []:
        if isinstance(ch, dict) and ch.get("id") in known and ch.get("presence") in KINDS:
            cid = ch["id"]
            # The strongest presence wins if the model lists a character twice.
            if cid not in out or KINDS.index(ch["presence"]) < KINDS.index(out[cid][0]):
                out[cid] = (ch["presence"], "opis")
    for raw in data.get("unknown_names") or []:
        ids = aliases.get(name_key(raw), set()) if isinstance(raw, str) else set()
        if len(ids) == 1 and (cid := next(iter(ids))) not in out:
            out[cid] = ("pominje_se", "ime")
    return out


def build(
    conn: sqlite3.Connection,
    models: tuple[str, ...],
    fixes: dict[int, dict[str, str]] | None = None,
) -> dict[str, Any]:
    known = {r[0] for r in conn.execute("SELECT id FROM characters")}
    fixes = fixes or {}
    unknown = sorted({cid for chars in fixes.values() for cid in chars} - known)
    if unknown:
        raise ValueError(f"not in the registry: {', '.join(unknown)}")
    aliases = _aliases(conn)
    order = sorted(aliases, key=len, reverse=True)  # "dragan jove torbica" before "dragan"
    pattern = _pattern(order)
    rows: list[tuple[int, str, str, str, int | None, int | None]] = []
    no_description = 0
    for eid, vid in conn.execute(
        "SELECT id, video_id FROM episodes WHERE retired=0 AND video_id IS NOT NULL ORDER BY id"
    ).fetchall():
        desc = index_description(conn, eid, models, vid)
        if desc is None:
            no_description += 1
            continue
        chars = episode_characters(json.loads(desc["data"]), known, aliases)
        for cid, presence in fixes.get(eid, {}).items():
            if presence == ABSENT:
                chars.pop(cid, None)
            else:
                chars[cid] = (presence, "vlasnik")
        rows += [(eid, cid, kind, src, None, None) for cid, (kind, src) in chars.items()]
        for idx, start, text in conn.execute(
            "SELECT idx, start_ms, text_fold FROM segments WHERE episode_id=? ORDER BY idx", (eid,)
        ):
            said: set[str] = set()
            for m in pattern.finditer(text):
                assert m.lastindex is not None
                ids = aliases[order[m.lastindex - 1]] & chars.keys()
                if len(ids) == 1:
                    said |= ids
            rows += [(eid, cid, "pominje_se", "transkript", idx, start) for cid in sorted(said)]
    with conn:
        conn.execute("DELETE FROM mentions")
        conn.executemany(
            "INSERT INTO mentions (episode_id, character_id, kind, source, segment_idx, start_ms) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
    by_source = Counter(r[3] for r in rows)
    episodes_per_char = Counter(cid for _, cid, _, src, _, _ in rows if src != "transkript")
    return {
        "rows": len(rows),
        "by_source": dict(by_source),
        "characters_with_episodes": len(episodes_per_char),
        "characters_without": sorted(known - episodes_per_char.keys()),
        "episodes_without_description": no_description,
    }
