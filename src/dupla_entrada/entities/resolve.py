"""Entity resolution: from the text a user typed to a company (card F1-08, rule RN-02).

Two separate pieces, on purpose:
  * `candidates(conn, text)` talks to the database and returns scored candidates;
  * `decide(candidates)` is PURE: it turns candidates into Resolved / Ambiguous / NotFound.
    This is the function the graph's `interrupt()` will use in F3-03, and the one tests
    can exercise without a database.

Order of the stages (the first stage with a hit wins; stages are never mixed):
    1. exact CD_CVM or CNPJ   2. exact normalized alias   3. trigram similarity

Names are normalized by the SQL function `normalize_name` (migration 004), so the aliases
in the index and the user's text go through the exact same code.

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import csv
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

import psycopg

# A company with a current filing counts as active. Stubs (NOT_IN_REGISTRY) come from the DFP index.
ACTIVE_STATUSES = frozenset({"ATIVO", "NOT_IN_REGISTRY"})
STAGE_EXACT = ("cvm_code", "cnpj", "alias")

# Thresholds chosen on the 30-name set of tests/data/entity_names.csv (see DECISIONS / Journal).
FLOOR = 0.5  # below this a trigram hit is noise (0.4 let generic words like "banco" through)
ACCEPT = 0.6  # minimum score to answer without asking
MARGIN = 0.1  # the best must beat the second company by this much


def token_coverage(query: str, alias: str, min_ratio: float = 0.8) -> float:
    """Fraction of the query words that appear (or nearly appear, for typos) in the alias. Pure.

    word_similarity alone lets one shared generic word carry a match ("xyzzy holdings" ~ "alfa holdings").
    Multiplying by this coverage punishes the words of the query that the alias does not have.
    """
    words = query.split()
    if not words:
        return 0.0
    candidates = alias.split()
    covered = sum(
        any(
            SequenceMatcher(None, word, other).ratio() >= min_ratio
            for other in candidates
        )
        for word in words
    )
    return covered / len(words)


@dataclass(frozen=True)
class Candidate:
    cvm_code: int
    name: str
    score: float
    via: str  # 'cvm_code' | 'cnpj' | 'alias' | 'trigram'
    is_active: bool


@dataclass(frozen=True)
class Resolved:
    candidate: Candidate


@dataclass(frozen=True)
class Ambiguous:
    candidates: tuple[Candidate, ...]  # at most 5: the options to show the user


@dataclass(frozen=True)
class NotFound:
    # Set when the text matched a cancelled company with no filings at all: the reason for the refusal.
    matched: Candidate | None = None


Decision = Resolved | Ambiguous | NotFound


# ---------------------------------------------------------------------------
# Pure decision
# ---------------------------------------------------------------------------


def _best_per_company(candidates: list[Candidate]) -> list[Candidate]:
    """One candidate per company (its best alias), highest score first, active first on ties."""
    best: dict[int, Candidate] = {}
    for candidate in candidates:
        current = best.get(candidate.cvm_code)
        if current is None or candidate.score > current.score:
            best[candidate.cvm_code] = candidate
    return sorted(best.values(), key=lambda c: (-c.score, not c.is_active, c.cvm_code))


def decide(
    candidates: list[Candidate],
    *,
    floor: float = FLOOR,
    accept: float = ACCEPT,
    margin: float = MARGIN,
) -> Decision:
    """Pure. Resolved if one company clearly wins, Ambiguous if the user must choose, else NotFound."""
    companies = _best_per_company(candidates)
    if not companies:
        return NotFound()

    exact = [c for c in companies if c.via in STAGE_EXACT]
    if exact:
        exact_active = [c for c in exact if c.is_active]
        if exact_active:
            # Same exact name as a cancelled company: the active one is the living entity.
            if len(exact_active) > 1:
                return Ambiguous(tuple(exact_active[:5]))
            # One exact hit, but ANOTHER living company also matches strongly by similarity
            # ("Banco Santander" is exactly "BANCO SANTANDER S.A." and close to "BANCO SANTANDER
            # (BRASIL) S.A."): the user may mean either, so ask instead of guessing.
            rivals = [
                c
                for c in companies
                if c.via == "trigram"
                and c.is_active
                and c.score >= accept
                and c.cvm_code != exact_active[0].cvm_code
            ]
            if rivals:
                return Ambiguous(tuple((exact_active + rivals)[:5]))
            return Resolved(exact_active[0])
        # Every exact hit is a cancelled company. If a living company also matches well, never pick
        # the dead one silently: ask ("Banco Santander S.A." cancelled vs "Banco Santander (Brasil)").
        living = [
            c
            for c in companies
            if c.via == "trigram" and c.is_active and c.score >= accept
        ]
        if living:
            return Ambiguous(tuple((exact + living)[:5]))
        return Resolved(exact[0]) if len(exact) == 1 else Ambiguous(tuple(exact[:5]))

    above = [c for c in companies if c.score >= floor]
    active = [c for c in above if c.is_active]
    pool = (
        active or above
    )  # prefer companies that are alive; fall back to cancelled ones
    if not pool:
        return NotFound()
    top = pool[0]
    clear_winner = len(pool) == 1 or top.score - pool[1].score >= margin
    if top.score >= accept and clear_winner:
        return Resolved(top)
    return Ambiguous(tuple(pool[:5]))


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

_BY_CVM_CODE = "SELECT cvm_code, legal_name, status FROM company WHERE cvm_code = %s"
_BY_CNPJ = "SELECT cvm_code, legal_name, status FROM company WHERE regexp_replace(cnpj, '\\D', '', 'g') = %s"
_BY_ALIAS = """
SELECT DISTINCT ON (a.cvm_code) a.cvm_code, a.alias, c.status
FROM company_alias a JOIN company c USING (cvm_code)
WHERE normalize_name(a.alias) = normalize_name(%s)
ORDER BY a.cvm_code, a.alias
"""
# word_similarity(query, alias) is high when the query is a word-bounded part of a longer name
# ("Santander" inside "Banco Santander (Brasil)"); plain similarity() punishes the extra words.
_TRIGRAM = """
SELECT a.cvm_code, a.alias, c.status, word_similarity(normalize_name(%(q)s), normalize_name(a.alias)) AS score,
       normalize_name(%(q)s) AS query_norm, normalize_name(a.alias) AS alias_norm
FROM company_alias a JOIN company c USING (cvm_code)
WHERE normalize_name(%(q)s) <%% normalize_name(a.alias)
ORDER BY score DESC, a.cvm_code
LIMIT 300
"""


def _rows_to_candidates(
    rows: list[tuple], via: str, score: float | None = None
) -> list[Candidate]:
    return [
        Candidate(
            row[0],
            row[1],
            score if score is not None else float(row[3]),
            via,
            row[2] in ACTIVE_STATUSES,
        )
        for row in rows
    ]


def _universe_codes(conn: psycopg.Connection, codes: list[int]) -> set[int]:
    if not codes:
        return set()
    rows = conn.execute(
        "SELECT cvm_code FROM universe_company WHERE cvm_code = ANY(%s)", (codes,)
    ).fetchall()
    return {row[0] for row in rows}


def _any_in_universe(conn: psycopg.Connection, codes: list[int]) -> bool:
    return bool(_universe_codes(conn, codes))


def candidates(
    conn: psycopg.Connection, text: str, *, floor: float = FLOOR
) -> list[Candidate]:
    """Stage 1 (code or CNPJ), else stage 2 (exact alias), else stage 3 (trigram)."""
    text = text.strip()
    if not text:
        return []
    digits = re.sub(r"\D", "", text)
    if text.isdigit() and len(text) <= 6:  # a CD_CVM
        found = _rows_to_candidates(
            conn.execute(_BY_CVM_CODE, (int(text),)).fetchall(), "cvm_code", 1.0
        )
        if found:
            return found
    elif len(digits) == 14:  # a CNPJ, with or without punctuation
        found = _rows_to_candidates(
            conn.execute(_BY_CNPJ, (digits,)).fetchall(), "cnpj", 1.0
        )
        if found:
            return found

    exact = _rows_to_candidates(
        conn.execute(_BY_ALIAS, (text,)).fetchall(), "alias", 1.0
    )
    active_exact = [c for c in exact if c.is_active]
    if active_exact and _any_in_universe(conn, [c.cvm_code for c in active_exact]):
        return exact
    # Active exact hits that are NOT in the project's universe do not end the search: a company
    # of the universe that matches strongly must be visible to decide(), which then asks.
    # ("Banco Santander" is exactly "BANCO SANTANDER S.A.", a filer outside the universe, and close
    # to "BANCO SANTANDER (BRASIL)", which is the one the project covers.)

    conn.execute(
        "SELECT set_config('pg_trgm.word_similarity_threshold', %s, true)",
        (str(floor),),
    )
    rows = conn.execute(_TRIGRAM, {"q": text}).fetchall()
    # score = word_similarity x the share of query words the alias covers (see token_coverage).
    fuzzy = [
        Candidate(
            row[0],
            row[1],
            float(row[3]) * token_coverage(row[4], row[5]),
            "trigram",
            row[2] in ACTIVE_STATUSES,
        )
        for row in rows
    ]
    # No exact hit, or only cancelled ones: keep the fuzzy hits so decide() can see a living match.
    exact_codes = {c.cvm_code for c in exact}
    fuzzy = [c for c in fuzzy if c.cvm_code not in exact_codes]
    if active_exact:  # only universe members may rival an active exact hit
        in_universe = _universe_codes(conn, [c.cvm_code for c in fuzzy])
        fuzzy = [c for c in fuzzy if c.cvm_code in in_universe]
    return exact + fuzzy


def _has_filings(conn: psycopg.Connection, cvm_code: int) -> bool:
    row = conn.execute(
        """SELECT EXISTS (SELECT 1 FROM dfp_document WHERE cvm_code = %(c)s)
               OR EXISTS (SELECT 1 FROM ipe_document WHERE cvm_code = %(c)s)""",
        {"c": cvm_code},
    ).fetchone()
    return bool(row and row[0])


def resolve(conn: psycopg.Connection, text: str) -> Decision:
    """`decide` plus one database check: a name that only matches a CANCELLED company with no filings
    ("Tesla" ~ "TESLA COMPANHIA SECURITIZADORA DE CRÉDITOS") is not a company we can answer about, so it is
    NotFound (the user most likely means another company), carrying the match to explain why."""
    decision = decide(candidates(conn, text))
    if isinstance(decision, Resolved):
        found = decision.candidate
        if (
            not found.is_active
            and found.via in ("alias", "trigram")
            and not _has_filings(conn, found.cvm_code)
        ):
            return NotFound(matched=found)
    return decision


# ---------------------------------------------------------------------------
# Manual aliases (D-05: the ticker and brand names are not in the CVM data)
# ---------------------------------------------------------------------------


def load_manual_aliases(conn: psycopg.Connection, csv_path: Path) -> int:
    """Insert the aliases of a seed CSV (cvm_code,alias). Idempotent. Returns new rows."""
    added = 0
    with (
        csv_path.open(encoding="utf-8", newline="") as file,
        conn.transaction(),
        conn.cursor() as cursor,
    ):
        for row in csv.DictReader(file):
            cursor.execute(
                "INSERT INTO company_alias (cvm_code, alias, source) VALUES (%s, %s, 'manual') "
                "ON CONFLICT (cvm_code, alias) DO NOTHING",
                (int(row["cvm_code"]), row["alias"].strip()),
            )
            added += cursor.rowcount
    return added


def main(csv_path: Path = Path("seeds/manual_aliases.csv")) -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        print(f"manual aliases added: {load_manual_aliases(conn, csv_path)}")


if __name__ == "__main__":
    main()
