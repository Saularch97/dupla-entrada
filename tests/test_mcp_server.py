"""MCP server (card F3-14), driven with the SDK's own client over an in-memory transport."""

import json

import pytest
from data_guard import needs_data
from mcp import Client

from dupla_entrada.config import settings
from dupla_entrada.mcp_server import INSTRUCTIONS, build_server
from dupla_entrada.tools import core
from dupla_entrada.tools.lc import build_tools
from dupla_entrada.tools.schemas import MetricName


@pytest.fixture
def server():
    return build_server(settings.tools_database_url)


def payload(result) -> dict:
    assert not result.is_error, result.content
    return result.structured_content or json.loads(result.content[0].text)


async def test_the_server_lists_the_same_tools_as_the_agent(server):
    async with Client(server) as client:
        listed = {t.name: t for t in (await client.list_tools()).tools}
    agent_tools = {t.name: t for t in build_tools(settings.tools_database_url)}
    assert set(listed) == set(agent_tools) >= {"get_metric", "search_documents"}
    assert listed["get_metric"].description == agent_tools["get_metric"].description


async def test_the_argument_schema_comes_from_the_same_definition(server):
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    schema = tools["get_metric"].input_schema
    assert set(schema["required"]) == {"cvm_code", "metric", "fiscal_year"}
    assert "net_income" in json.dumps(
        schema
    )  # the metric enum is exposed to the client


@needs_data
async def test_get_metric_over_mcp_returns_the_same_result_with_provenance(server):
    async with Client(server) as client:
        result = await client.call_tool(
            "get_metric",
            {"cvm_code": 9512, "metric": "net_income", "fiscal_year": 2025},
        )
    got = payload(result)
    assert got.get("status", "ok") != "error"
    first = got["results"][0] if "results" in got else got
    assert first["metric"] == "net_income" and first["provenance"][0]["account_code"]
    import psycopg

    with psycopg.connect(settings.tools_database_url) as conn:
        direct = core.get_metric(
            conn,
            cvm_code=9512,
            metric=MetricName.NET_INCOME,
            fiscal_year=2025,
            scope=None,
            base_metric=None,
        )
    direct_first = direct["results"][0] if "results" in direct else direct
    assert first["value"] == direct_first["value"]  # one implementation, two doors


async def test_a_missing_account_stays_an_explicit_error_over_mcp(server):
    async with Client(server) as client:
        result = await client.call_tool(
            "get_metric",
            {"cvm_code": 9512, "metric": "net_income", "fiscal_year": 1990},
        )
    text = json.dumps(payload(result), ensure_ascii=False)
    assert "PeriodNotFound" in text or "error" in text.lower()


async def test_invalid_arguments_are_rejected_by_the_schema(server):
    async with Client(server) as client:
        result = await client.call_tool(
            "get_metric",
            {"cvm_code": "not-a-number", "metric": "net_income", "fiscal_year": 2025},
        )
    assert result.is_error


def test_the_instructions_say_that_the_verifier_does_not_run_here():
    assert "não verifica" in INSTRUCTIONS and "Fonte: CVM" in INSTRUCTIONS
