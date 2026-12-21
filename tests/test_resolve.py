"""Tests for entities/resolve.py and sql/004 (card F1-08, rule RN-02).

`decide` is pure and needs no database. The SQL and `candidates` tests use a throw-away schema.
The last test runs the 30+ real names against the registry you loaded (skipped if it is empty).
"""

import csv
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from data_guard import needs_data
from eval_resolve import outcome

from dupla_entrada.config import settings
from dupla_entrada.db.migrate import migrate
from dupla_entrada.entities.resolve import (
    Ambiguous,
    Candidate,
    NotFound,
    Resolved,
    candidates,
    decide,
    load_manual_aliases,
    resolve,
    token_coverage,
)

# --- decide(): pure ----------------------------------------------------------------


def cand(
    code: int, score: float = 1.0, via: str = "alias", active: bool = True
) -> Candidate:
    return Candidate(code, f"company {code}", score, via, active)


def test_no_candidates_is_not_found():
    assert decide([]) == NotFound()


def test_one_exact_company_is_resolved():
    assert decide([cand(1)]) == Resolved(cand(1))


def test_two_aliases_of_the_same_company_still_count_as_one_company():
    assert decide([cand(1), cand(1)]) == Resolved(cand(1))


def test_two_active_companies_with_the_same_exact_name_are_ambiguous():
    assert isinstance(decide([cand(1), cand(2)]), Ambiguous)


def test_exact_name_shared_with_a_cancelled_company_resolves_to_the_active_one():
    assert decide([cand(1, active=False), cand(2)]) == Resolved(cand(2))


def test_only_a_cancelled_exact_match_is_still_resolved():
    """A user may really ask about a company that no longer exists."""
    assert decide([cand(1, active=False)]) == Resolved(cand(1, active=False))


def test_cancelled_exact_match_plus_a_strong_living_match_asks_instead_of_picking_the_dead_one():
    """The 'Banco Santander' case found while tuning."""
    decision = decide([cand(868, active=False), cand(20532, 1.0, "trigram")])

    assert isinstance(decision, Ambiguous)
    assert {c.cvm_code for c in decision.candidates} == {868, 20532}


def test_a_weak_living_fuzzy_match_does_not_override_a_cancelled_exact_match():
    assert decide([cand(868, active=False), cand(20532, 0.55, "trigram")]) == Resolved(
        cand(868, active=False)
    )


def test_trigram_clear_winner_is_resolved():
    assert decide([cand(1, 0.9, "trigram"), cand(2, 0.6, "trigram")]) == Resolved(
        cand(1, 0.9, "trigram")
    )


def test_trigram_close_scores_are_ambiguous():
    assert isinstance(
        decide([cand(1, 0.9, "trigram"), cand(2, 0.85, "trigram")]), Ambiguous
    )


def test_trigram_below_accept_asks_and_below_floor_is_not_found():
    assert isinstance(
        decide([cand(1, 0.55, "trigram")]), Ambiguous
    )  # between floor and accept
    assert decide([cand(1, 0.45, "trigram")]) == NotFound()  # below the floor


def test_a_living_company_beats_a_cancelled_one_with_a_higher_score():
    cancelled = cand(1, 1.0, "trigram", active=False)
    living = cand(2, 0.7, "trigram")

    assert decide([cancelled, living]) == Resolved(living)


def test_ambiguous_lists_at_most_five_options():
    many = [cand(i, 0.8, "trigram") for i in range(1, 12)]

    decision = decide(many)

    assert isinstance(decision, Ambiguous)
    assert len(decision.candidates) == 5


def test_thresholds_can_be_changed_per_call():
    candidates_ = [cand(1, 0.9, "trigram"), cand(2, 0.85, "trigram")]

    assert isinstance(decide(candidates_), Ambiguous)
    assert isinstance(decide(candidates_, margin=0.01), Resolved)


# --- SQL and candidates(): isolated schema -----------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    migrate(connection)
    companies = [
        (19348, "60.872.504/0001-23", "ITAÚ UNIBANCO HOLDING S.A.", "ATIVO"),
        (7617, "61.532.644/0001-15", "ITAUSA S.A.", "ATIVO"),
        (1287, "60.701.190/0001-04", "ITAU UNIBANCO S.A.", "CANCELADA"),
        (9512, "33.000.167/0001-01", "PETRÓLEO BRASILEIRO S.A. - PETROBRAS", "ATIVO"),
        (80001, "00.000.000/0000-00", "FOREIGN ONE LTD", "NOT_IN_REGISTRY"),
        (80002, "00.000.000/0000-00", "FOREIGN TWO INC", "NOT_IN_REGISTRY"),
    ]
    for code, cnpj, name, status in companies:
        connection.execute(
            "INSERT INTO company (cvm_code, cnpj, legal_name, status) VALUES (%s, %s, %s, %s)",
            (code, cnpj, name, status),
        )
        connection.execute(
            "INSERT INTO company_alias VALUES (%s, %s, 'legal_name')", (code, name)
        )
    connection.execute(
        "INSERT INTO company_alias VALUES (9512, 'PETROBRAS', 'trade_name')"
    )
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(
            f"DROP SCHEMA {schema} CASCADE"
        )  # only the schema this test created
        admin.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Petrobrás S.A.", "petrobras"),
        ("PETROBRAS", "petrobras"),
        ("BCO BRASIL S/A", "banco brasil"),
        ("Itaú  Unibanco   Holding S.A.", "itau unibanco holding"),
        (
            "Companhia Energética de Minas Gerais - CEMIG",
            "energetica de minas gerais cemig",
        ),
        ("Magazine Luiza SA", "magazine luiza"),
        ("B3 S.A. - Brasil, Bolsa, Balcão", "b3 brasil bolsa balcao"),
    ],
)
def test_normalize_name(conn, raw, expected):
    assert conn.execute("SELECT normalize_name(%s)", (raw,)).fetchone() == (expected,)


@pytest.mark.integration
def test_stage_1_cvm_code_and_cnpj_with_or_without_punctuation(conn):
    by_code = candidates(conn, "9512")
    by_cnpj = candidates(conn, "33.000.167/0001-01")
    by_digits = candidates(conn, "33000167000101")

    assert [(c.cvm_code, c.via) for c in by_code] == [(9512, "cvm_code")]
    assert [(c.cvm_code, c.via) for c in by_cnpj] == [(9512, "cnpj")]
    assert [c.cvm_code for c in by_digits] == [9512]


@pytest.mark.integration
def test_foreign_issuers_sharing_the_placeholder_cnpj_are_ambiguous(conn):
    """F8: foreign issuers all have CNPJ 00.000.000/0000-00."""
    decision = resolve(conn, "00.000.000/0000-00")

    assert isinstance(decision, Ambiguous)
    assert {c.cvm_code for c in decision.candidates} == {80001, 80002}


@pytest.mark.integration
def test_stage_2_exact_alias_ignores_accents_case_and_legal_suffix(conn):
    decision = resolve(conn, "petrobrás sa")

    assert decision == Resolved(Candidate(9512, "PETROBRAS", 1.0, "alias", True))


@pytest.mark.integration
def test_itau_is_not_itausa_and_the_active_company_wins_over_the_cancelled_namesake(
    conn,
):
    unibanco = resolve(
        conn, "Itau Unibanco"
    )  # exact for the cancelled one, fuzzy for the active one
    itausa = resolve(conn, "Itaúsa")

    assert isinstance(unibanco, Ambiguous) or (
        isinstance(unibanco, Resolved) and unibanco.candidate.cvm_code == 19348
    )
    assert itausa.candidate.cvm_code == 7617  # type: ignore[union-attr]


@pytest.mark.integration
def test_stage_3_trigram_finds_a_typo(conn):
    found = candidates(conn, "Petrobas")

    assert found and found[0].cvm_code == 9512
    assert found[0].via == "trigram"


@pytest.mark.integration
def test_empty_text_and_nonsense_find_nothing(conn):
    assert candidates(conn, "   ") == []
    assert resolve(conn, "zzzzqqqq") == NotFound()


@pytest.mark.integration
def test_manual_aliases_load_is_idempotent_and_resolves_an_abbreviation(conn, tmp_path):
    seed = tmp_path / "aliases.csv"
    seed.write_text("cvm_code,alias\n9512,Petrô\n19348,Itaú\n", encoding="utf-8")

    first = load_manual_aliases(conn, seed)
    second = load_manual_aliases(conn, seed)

    assert (first, second) == (2, 0)
    assert resolve(conn, "Itaú").candidate.cvm_code == 19348  # type: ignore[union-attr]


@pytest.mark.integration
def test_manual_alias_for_an_unknown_company_is_refused(conn, tmp_path):
    seed = tmp_path / "aliases.csv"
    seed.write_text("cvm_code,alias\n999999,Ghost\n", encoding="utf-8")

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        load_manual_aliases(conn, seed)


# --- The real names, against the registry in your database ----------------------------------


@pytest.mark.integration
def test_the_golden_names_never_resolve_to_a_wrong_company():
    with psycopg.connect(settings.database_url) as real:
        loaded = real.execute("SELECT count(*) FROM company").fetchone()[0]  # type: ignore[index]
        manual = real.execute(
            "SELECT count(*) FROM company_alias WHERE source = 'manual'"
        ).fetchone()[0]  # type: ignore[index]
        if loaded < 2500 or manual == 0:
            pytest.skip(
                "load the registry and the manual aliases first (see the F1-04 and F1-08 commands)"
            )
        cases = list(
            csv.DictReader(
                Path("tests/data/entity_names.csv")
                .read_text(encoding="utf-8")
                .splitlines()
            )
        )
        results = {
            row["name"]: outcome(row["expected"], resolve(real, row["name"]))
            for row in cases
        }

    wrong = [name for name, result in results.items() if result == "wrong_resolved"]
    correct = sum(result == "correct" for result in results.values())
    assert wrong == []  # the costly error: answering with the wrong company
    assert correct / len(results) >= 0.9


# --- regression found by E4: one shared generic word must not carry a match ------------------------


def test_token_coverage_counts_the_query_words_the_alias_has():
    assert token_coverage("xyzzy holdings", "alfa holdings") == 0.5
    assert token_coverage("santander", "banco santander brasil") == 1.0
    assert token_coverage("petrobas", "petrobras") == 1.0  # a typo still covers
    assert token_coverage("", "x") == 0.0


@pytest.mark.integration
def test_a_shared_generic_word_is_not_enough_to_resolve(conn):
    add = conn.execute
    add(
        "INSERT INTO company (cvm_code, cnpj, legal_name, status) VALUES (900, '90', 'ALFA HOLDINGS S.A.', 'ATIVO')"
    )
    add("INSERT INTO company_alias VALUES (900, 'ALFA HOLDINGS S.A.', 'legal_name')")
    conn.commit()

    assert resolve(conn, "Xyzzy Holdings") == NotFound()
    assert resolve(conn, "Alfa Holdings").candidate.cvm_code == 900  # type: ignore[union-attr]


def test_one_active_exact_hit_with_a_strong_living_rival_asks_instead_of_picking():
    """Found by the first scheduled refresh: the 2025 ZIP added a filer named exactly
    "BANCO SANTANDER S.A.", which silently captured the question about Santander Brasil."""
    decision = decide([cand(80241, 1.0, "alias"), cand(20532, 1.0, "trigram")])
    assert isinstance(decision, Ambiguous)
    assert {c.cvm_code for c in decision.candidates} == {80241, 20532}


def test_one_active_exact_hit_with_only_a_weak_rival_still_resolves():
    decision = decide([cand(9512, 1.0, "alias"), cand(1, 0.45, "trigram")])
    assert isinstance(decision, Resolved) and decision.candidate.cvm_code == 9512


@needs_data
def test_banco_santander_asks_which_one_with_the_real_registry():
    import psycopg

    from dupla_entrada.config import settings
    from dupla_entrada.entities.resolve import resolve

    with psycopg.connect(settings.database_url) as conn:
        decision = resolve(conn, "Banco Santander")
    assert isinstance(decision, Ambiguous)
    assert 20532 in {
        c.cvm_code for c in decision.candidates
    }  # the one in the project's universe


def _add_cancelled_company(conn, code, name, *, with_filing):
    conn.execute(
        "INSERT INTO company (cvm_code, cnpj, legal_name, status) VALUES (%s, NULL, %s, 'CANCELADA')",
        (code, name),
    )
    conn.execute(
        "INSERT INTO company_alias VALUES (%s, %s, 'legal_name')", (code, name)
    )
    if with_filing:
        conn.execute(
            "INSERT INTO dfp_document VALUES (%s, %s, '2019-12-31', 1, 'DFP', '2020-03-01', NULL)",
            (code, code),
        )
    conn.commit()


@pytest.mark.integration
def test_a_name_that_only_matches_a_cancelled_company_without_filings_is_not_found(
    conn,
):
    """The Tesla case: 'Tesla' is a word of a dead securitiser's old name; nothing can be answered about it."""
    _add_cancelled_company(
        conn, 19526, "TESLA COMPANHIA SECURITIZADORA DE CRÉDITOS", with_filing=False
    )

    decision = resolve(conn, "Tesla")

    assert isinstance(decision, NotFound)
    assert decision.matched is not None and decision.matched.cvm_code == 19526


@pytest.mark.integration
def test_a_cancelled_company_that_has_filings_still_resolves(conn):
    """The refusal is for companies with nothing to say, not for every cancelled company."""
    _add_cancelled_company(conn, 5555, "ANTIGA INDUSTRIA TEXTIL S.A.", with_filing=True)

    decision = resolve(conn, "Antiga Industria Textil")

    assert isinstance(decision, Resolved) and decision.candidate.cvm_code == 5555


@pytest.mark.integration
def test_a_cvm_code_is_never_turned_into_not_found(conn):
    """Typing the code of a cancelled company is explicit: it resolves, and the data tools then say no data."""
    _add_cancelled_company(
        conn, 19526, "TESLA COMPANHIA SECURITIZADORA DE CRÉDITOS", with_filing=False
    )

    assert isinstance(resolve(conn, "19526"), Resolved)
