"""Account map spike (card F1-09): test the RN-09 hypotheses on every company loaded in 2025.

    uv run python scripts/account_map_spike.py

Population: the current document of each company and fiscal year, `latest` period, consolidated
scope (individual when the company has no consolidated statements, RN-06). Read-only SQL.
"""

import sys

sys.path.insert(0, "src")

from dupla_entrada.config import settings
from dupla_entrada.db.conn import get_conn

SETUP = """
CREATE TEMP VIEW pop AS
SELECT a.cvm_code, a.statement, a.account_code, a.account_name, a.value_brl, a.scope,
       coalesce(c.plan_type, 'unknown') AS plan, a.ref_date
FROM dfp_account a
JOIN v_current_dfp_document d ON (d.cvm_code, d.ref_date, d.version) = (a.cvm_code, a.ref_date, a.version)
JOIN company c ON c.cvm_code = a.cvm_code
WHERE a.period_order = 'latest' AND a.column_name = ''
  AND a.scope = CASE WHEN EXISTS (
        SELECT 1 FROM dfp_account x WHERE x.cvm_code = a.cvm_code AND x.ref_date = a.ref_date
        AND x.version = a.version AND x.scope = 'consolidated') THEN 'consolidated' ELSE 'individual' END
"""


def show(conn, title: str, sql: str, params=None) -> None:
    print(f"\n## {title}")
    cur = conn.execute(sql, params)
    cols = [d.name for d in cur.description]
    print(" | ".join(cols))
    for row in cur.fetchall():
        print(" | ".join(str(v)[:60] for v in row))


def main() -> None:
    with get_conn(settings.database_url) as conn:
        conn.execute(SETUP)
        show(
            conn,
            "Population: companies by plan type and scope used",
            """
            SELECT plan, scope, count(DISTINCT (cvm_code, ref_date)) AS company_periods
            FROM pop WHERE statement = 'DRE' GROUP BY 1, 2 ORDER BY 1, 2""",
        )

        show(
            conn,
            "Hypothesis: net_income = level-2 account right before 3.99 (DRE)",
            """
            WITH lvl2 AS (SELECT * FROM pop WHERE statement = 'DRE' AND account_code ~ '^3\\.[0-9]{2}$' AND account_code <> '3.99'),
            last2 AS (SELECT DISTINCT ON (cvm_code, ref_date) * FROM lvl2 ORDER BY cvm_code, ref_date, account_code DESC)
            SELECT plan, account_code, left(account_name, 44) AS name, count(*) AS companies
            FROM last2 GROUP BY 1, 2, 3 ORDER BY 1, 4 DESC""",
        )

        show(
            conn,
            "net_income rule check: name must be a profit/loss line",
            """
            WITH lvl2 AS (SELECT * FROM pop WHERE statement = 'DRE' AND account_code ~ '^3\\.[0-9]{2}$' AND account_code <> '3.99'),
            last2 AS (SELECT DISTINCT ON (cvm_code, ref_date) * FROM lvl2 ORDER BY cvm_code, ref_date, account_code DESC)
            SELECT plan, count(*) AS companies, count(*) FILTER (WHERE account_name ~* 'lucro|preju') AS name_ok,
                   count(*) FILTER (WHERE account_name !~* 'lucro|preju') AS exceptions
            FROM last2 GROUP BY 1 ORDER BY 1""",
        )

        show(
            conn,
            "net_income exceptions (name is not a profit/loss line)",
            """
            WITH lvl2 AS (SELECT * FROM pop WHERE statement = 'DRE' AND account_code ~ '^3\\.[0-9]{2}$' AND account_code <> '3.99'),
            last2 AS (SELECT DISTINCT ON (cvm_code, ref_date) * FROM lvl2 ORDER BY cvm_code, ref_date, account_code DESC)
            SELECT cvm_code, plan, account_code, left(account_name, 50) AS name FROM last2
            WHERE account_name !~* 'lucro|preju' ORDER BY 1 LIMIT 15""",
        )

        show(
            conn,
            "Hypothesis: equity at BPP 2.03 (non-financial) / a level-2 'Patrimonio Liquido' (banks)",
            """
            SELECT plan, account_code, left(account_name, 44) AS name, count(*) AS companies
            FROM pop WHERE statement = 'BPP' AND account_code ~ '^2\\.[0-9]{2}$' AND account_name ~* 'patrim.nio l.quido'
            GROUP BY 1, 2, 3 ORDER BY 1, 4 DESC""",
        )

        show(
            conn,
            "equity: companies with NO level-2 equity account found",
            """
            SELECT plan, count(DISTINCT (cvm_code, ref_date)) FILTER (WHERE has_eq = 0) AS without_equity, count(*) AS total FROM (
              SELECT plan, cvm_code, ref_date,
                     count(*) FILTER (WHERE statement = 'BPP' AND account_code ~ '^2\\.[0-9]{2}$' AND account_name ~* 'patrim.nio l.quido') AS has_eq
              FROM pop WHERE statement = 'BPP' GROUP BY 1, 2, 3) t GROUP BY 1 ORDER BY 1""",
        )

        show(
            conn,
            "Hypothesis: total_assets = BPA '1'; and BPP '2' = BPA '1' (balance identity)",
            """
            SELECT p.plan, count(*) AS companies,
                   count(*) FILTER (WHERE a.account_name ~* 'ativo total') AS bpa1_is_total_assets,
                   count(*) FILTER (WHERE l.account_name ~* 'passivo total') AS bpp2_is_total,
                   count(*) FILTER (WHERE a.value_brl = l.value_brl) AS identity_holds
            FROM pop a JOIN pop l ON (l.cvm_code, l.ref_date) = (a.cvm_code, a.ref_date) AND l.statement = 'BPP' AND l.account_code = '2'
            JOIN (SELECT DISTINCT cvm_code, plan FROM pop) p ON p.cvm_code = a.cvm_code
            WHERE a.statement = 'BPA' AND a.account_code = '1' GROUP BY 1 ORDER BY 1""",
        )

        show(
            conn,
            "Hypothesis: cash at BPA 1.01.01 (names seen)",
            """
            SELECT plan, left(account_name, 52) AS name, count(*) AS companies
            FROM pop WHERE statement = 'BPA' AND account_code = '1.01.01' GROUP BY 1, 2 ORDER BY 1, 3 DESC LIMIT 14""",
        )

        show(
            conn,
            "cash: non-financials with and without 1.01.01 (name containing 'caixa')",
            """
            SELECT count(*) AS non_fin_total,
                   count(*) FILTER (WHERE has_cash = 1) AS with_cash_at_1_01_01,
                   count(*) FILTER (WHERE has_cash = 0) AS without
            FROM (SELECT cvm_code, ref_date,
                  count(*) FILTER (WHERE statement = 'BPA' AND account_code = '1.01.01' AND account_name ~* 'caixa')::int AS has_cash
                  FROM pop WHERE plan = 'non_financial' AND statement = 'BPA' GROUP BY 1, 2) t""",
        )

        show(
            conn,
            "Banks: cash candidates at BPA level 2 (names)",
            """
            SELECT account_code, left(account_name, 48) AS name, count(*) AS banks
            FROM pop WHERE plan = 'bank' AND statement = 'BPA' AND account_code ~ '^1\\.[0-9]{2}$'
            GROUP BY 1, 2 ORDER BY 3 DESC, 1 LIMIT 8""",
        )

        show(
            conn,
            "Hypothesis: gross_debt = loans at 2.01.04 (current) + 2.02.01 (non-current): names seen",
            """
            SELECT account_code, left(account_name, 40) AS name, count(*) AS companies
            FROM pop WHERE plan = 'non_financial' AND statement = 'BPP' AND account_code IN ('2.01.04', '2.02.01')
            GROUP BY 1, 2 ORDER BY 1, 3 DESC""",
        )

        show(
            conn,
            "gross_debt: non-financials with both loan accounts / only one / none",
            """
            SELECT count(*) AS non_fin_total, count(*) FILTER (WHERE cur AND non_cur) AS both,
                   count(*) FILTER (WHERE cur <> non_cur) AS only_one, count(*) FILTER (WHERE NOT cur AND NOT non_cur) AS none
            FROM (SELECT cvm_code, ref_date,
                  bool_or(account_code = '2.01.04' AND account_name ~* 'empr.stimos') AS cur,
                  bool_or(account_code = '2.02.01' AND account_name ~* 'empr.stimos') AS non_cur
                  FROM pop WHERE plan = 'non_financial' AND statement = 'BPP' GROUP BY 1, 2) t""",
        )

        show(
            conn,
            "Hypothesis: EPS in sub-accounts of 3.99 (DRE): what exists per company",
            """
            SELECT plan, count(*) AS companies,
                   count(*) FILTER (WHERE has_3_99_01_01) AS with_3_99_01_01,
                   count(*) FILTER (WHERE n_sub = 0) AS no_sub_accounts,
                   count(*) FILTER (WHERE v_3_99 = 0 AND n_sub > 0) AS parent_zero_with_subs
            FROM (SELECT plan, cvm_code, ref_date,
                  bool_or(account_code = '3.99.01.01') AS has_3_99_01_01,
                  count(*) FILTER (WHERE account_code LIKE '3.99.%') AS n_sub,
                  max(value_brl) FILTER (WHERE account_code = '3.99') AS v_3_99
                  FROM pop WHERE statement = 'DRE' AND account_code LIKE '3.99%' GROUP BY 1, 2, 3) t GROUP BY 1 ORDER BY 1""",
        )

        show(
            conn,
            "EPS sub-account names seen",
            """
            SELECT account_code, left(account_name, 50) AS name, count(*) AS companies
            FROM pop WHERE statement = 'DRE' AND account_code LIKE '3.99.%' GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 10""",
        )

        show(
            conn,
            "revenue (non-financial) = DRE 3.01 and gross_profit = 3.03: names seen",
            """
            SELECT account_code, left(account_name, 46) AS name, count(*) AS companies
            FROM pop WHERE plan = 'non_financial' AND statement = 'DRE' AND account_code IN ('3.01', '3.03')
            GROUP BY 1, 2 ORDER BY 1, 3 DESC LIMIT 12""",
        )

        show(
            conn,
            "Banks: DRE 3.01 and 3.03 (different metric, F9)",
            """
            SELECT account_code, left(account_name, 46) AS name, count(*) AS banks
            FROM pop WHERE plan = 'bank' AND statement = 'DRE' AND account_code IN ('3.01', '3.03')
            GROUP BY 1, 2 ORDER BY 1, 3 DESC""",
        )


if __name__ == "__main__":
    main()
