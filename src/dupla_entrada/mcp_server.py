"""MCP server exposing the same tools the agent uses (card F3-14).

    uv run python -m dupla_entrada.mcp_server            # stdio, for a desktop client
    uv run python -m dupla_entrada.mcp_server --http     # streamable HTTP on port 8765

There is no second implementation: each MCP tool is the LangChain tool's own function from
`tools/lc.py`, so names, descriptions and argument schemas are the ones the agent's LLM sees, and
`get_metric` returns the same `NumericResult` with provenance. The connection is the read-only role
(`tools_database_url`). What MCP changes is only who calls: any MCP client, not our graph.

Not exposed: the graph itself. A client that wants a verified final answer uses the API
(`POST /ask`); through MCP it gets the tools and does its own reasoning, so **the verifier does not
run**. That is the main limit of this surface, and it is stated in the server instructions.
"""

import sys

from mcp.server.mcpserver import MCPServer  # mcp 2.x: FastMCP was renamed

from dupla_entrada.config import settings
from dupla_entrada.tools.lc import build_tools

INSTRUCTIONS = (
    "Dados de empresas listadas na B3 a partir da CVM (Portal Dados Abertos, licença ODbL; cite 'Fonte: CVM'). "
    "Use resolve_company para obter o cvm_code, get_metric para qualquer número (com proveniência) e "
    "search_documents para contexto textual. Números só devem vir de get_metric: este servidor não "
    "verifica o texto que o cliente escreve depois."
)


def build_server(database_url: str | None = None) -> MCPServer:
    server = MCPServer("dupla-entrada", instructions=INSTRUCTIONS)
    for tool in build_tools(database_url or settings.tools_database_url):
        server.add_tool(tool.func, name=tool.name, description=tool.description)
    return server


if __name__ == "__main__":
    if "--http" in sys.argv:
        build_server().run("streamable-http", host="127.0.0.1", port=8765)
    else:
        build_server().run("stdio")
