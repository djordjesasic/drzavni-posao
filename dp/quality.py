"""Quality report after the full run (PLAN phase 2, points 4 and 6).

- Unknown names: names the descriptions list in unknown_names (fictional characters not in
  the registry), grouped by search form, with the number of episodes, so the owner can add
  them to characters.yaml or merge them with a character already there.
- Character ids a description used that are not in the registry.
- Episodes with little text for their length, or many segments of no known voice.
"""

import difflib
import json
import re
import sqlite3
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from dp.enrich.store import index_description
from dp.text import fold

_PARENS = re.compile(r"\s*\([^)]*\)")
SIMILAR_CUTOFF = 0.8  # difflib ratio: "sabina" ~ "sabine" (0.83), "sekeresi" ~ "serekes" (0.8)
LOW_TEXT_SHARE = 0.5  # below half of the median characters per minute
OTHER_SHARE = 0.3  # PLAN: more than 30% of segments "other"


@dataclass
class Name:
    key: str  # search form, without "(...)"
    variants: Counter[str] = field(default_factory=Counter)
    episodes: set[int] = field(default_factory=set)
    registry: str | None = None  # character id with this exact name or alias
    close_registry: list[str] = field(default_factory=list)  # "id (alias)"
    close_unknown: list[str] = field(default_factory=list)  # other unknown names, by key


def name_key(name: str) -> str:
    return fold(_PARENS.sub("", name)).strip(" .,;:-\"'„“”")


def _registry(conn: sqlite3.Connection) -> dict[str, str]:
    """Search form of every name and alias -> character id."""
    out = {fold(r[1]): r[0] for r in conn.execute("SELECT id, name FROM characters")}
    out.update({r[1]: r[0] for r in conn.execute("SELECT character_id, alias_fold FROM aliases")})
    return out


def unknown_names(
    conn: sqlite3.Connection, models: tuple[str, ...]
) -> tuple[list[Name], Counter[str], int]:
    """(names by episode count, then key; unregistered character ids; episodes read)."""
    names: dict[str, Name] = {}
    bad_ids: Counter[str] = Counter()
    known_ids = {r[0] for r in conn.execute("SELECT id FROM characters")}
    read = 0
    for eid, vid in conn.execute(
        "SELECT id, video_id FROM episodes WHERE retired=0 AND video_id IS NOT NULL ORDER BY id"
    ).fetchall():
        row = index_description(conn, eid, models, vid)
        if row is None:
            continue
        read += 1
        data = json.loads(row["data"])
        for raw in data.get("unknown_names") or []:
            if not isinstance(raw, str) or not (key := name_key(raw)):
                continue
            n = names.setdefault(key, Name(key))
            n.variants[raw.strip()] += 1
            n.episodes.add(eid)
        for ch in data.get("characters") or []:
            cid = ch.get("id") if isinstance(ch, dict) else None
            if cid and cid not in known_ids:
                bad_ids[cid] += 1

    registry = _registry(conn)
    reg_keys = list(registry)
    keys = list(names)
    for n in names.values():
        n.registry = registry.get(n.key)
        if n.registry is None:
            close = difflib.get_close_matches(n.key, reg_keys, n=3, cutoff=SIMILAR_CUTOFF)
            n.close_registry = [f"{registry[k]} ({k})" for k in close]
        n.close_unknown = [
            k
            for k in difflib.get_close_matches(n.key, keys, n=4, cutoff=SIMILAR_CUTOFF)
            if k != n.key
        ]
    ordered = sorted(names.values(), key=lambda n: (-len(n.episodes), n.key))
    return ordered, bad_ids, read


@dataclass
class TextFlags:
    median: float  # characters per minute
    low_text: list[tuple[int, str, float]]  # (episode, title, chars per minute)
    other: list[tuple[int, str, float]]  # (episode, title, share of "other")


def text_flags(conn: sqlite3.Connection, noted: set[int]) -> TextFlags:
    """Episodes with little text for their length, and with many "other" segments; episodes
    with owner notes are left out (the owner already explained them)."""
    rows = conn.execute(
        """SELECT e.id, e.title, e.duration_s,
                  (SELECT COALESCE(SUM(length(text)), 0) FROM segments s WHERE s.episode_id = e.id),
                  (SELECT COUNT(*) FROM segments s WHERE s.episode_id = e.id),
                  (SELECT COUNT(*) FROM segments s WHERE s.episode_id = e.id AND s.actor = 'other')
           FROM episodes e WHERE e.retired = 0 AND e.video_id IS NOT NULL AND e.duration_s > 0"""
    ).fetchall()
    per_min = {r[0]: r[3] / r[2] * 60 for r in rows}
    median = statistics.median(per_min.values()) if per_min else 0.0
    low = [
        (r[0], r[1], round(per_min[r[0]])) for r in rows
        if per_min[r[0]] < median * LOW_TEXT_SHARE and r[0] not in noted
    ]  # fmt: skip
    other = [
        (r[0], r[1], round(r[5] / r[4], 2)) for r in rows
        if r[4] and r[5] / r[4] > OTHER_SHARE and r[0] not in noted
    ]  # fmt: skip
    return TextFlags(median, sorted(low, key=lambda x: x[2]), sorted(other, key=lambda x: -x[2]))


def render(
    names: list[Name],
    bad_ids: Counter[str],
    read: int,
    flags: TextFlags,
    min_episodes: int,
) -> str:
    shown = [n for n in names if len(n.episodes) >= min_episodes]
    lines = [
        "# Izveštaj o kvalitetu",
        "",
        f"Pročitano opisa: {read}. Nepoznatih imena: {len(names)} različitih; "
        f"u tabeli su ona iz najmanje {min_episodes} epizode ({len(shown)}).",
        "",
        "## Nepoznata imena",
        "",
        "Za svako ime: dodaj novi lik u `characters.yaml`, dodaj ga kao nadimak postojećeg, "
        "ili ga preskoči (šum, opšta imenica, stvarna osoba).",
        "",
        "| Ime | Epizoda | Zapisi | Primeri epizoda | U registru / slično |",
        "| --- | ---: | --- | --- | --- |",
    ]
    for n in shown:
        variants = ", ".join(f"{v} ({c})" if c > 1 else v for v, c in n.variants.most_common(4))
        eps = ", ".join(str(e) for e in sorted(n.episodes)[:6])
        hints = []
        if n.registry:
            hints.append(f"**već u registru: {n.registry}**")
        hints += [f"lik? {x}" for x in n.close_registry]
        hints += [f"slično: {x}" for x in n.close_unknown]
        lines.append(f"| {n.key} | {len(n.episodes)} | {variants} | {eps} | {'; '.join(hints)} |")
    if bad_ids:
        lines += ["", "## Id-jevi likova kojih nema u registru", ""]
        lines += [f"- `{cid}`: {c}" for cid, c in bad_ids.most_common()]
    lines += [
        "",
        "## Malo teksta za trajanje",
        "",
        f"Ispod polovine medijane ({flags.median:.0f} znakova u minuti); "
        "epizode sa tvojim napomenama su izostavljene.",
        "",
    ]
    lines += [f"- {e} {t}: {v} zn/min" for e, t, v in flags.low_text] or ["- nema"]
    lines += ["", f"## Više od {OTHER_SHARE:.0%} segmenata „drugi“", ""]
    lines += [f"- {e} {t}: {v:.0%}" for e, t, v in flags.other] or ["- nema"]
    return "\n".join(lines) + "\n"


def report(
    conn: sqlite3.Connection, models: tuple[str, ...], noted: set[int], min_episodes: int = 3
) -> tuple[str, dict[str, Any]]:
    names, bad_ids, read = unknown_names(conn, models)
    flags = text_flags(conn, noted)
    summary = {
        "descriptions": read,
        "unknown_names": len(names),
        "shown": sum(1 for n in names if len(n.episodes) >= min_episodes),
        "already_in_registry": sum(1 for n in names if n.registry),
        "unregistered_ids": len(bad_ids),
        "low_text": len(flags.low_text),
        "other": len(flags.other),
    }
    return render(names, bad_ids, read, flags, min_episodes), summary
