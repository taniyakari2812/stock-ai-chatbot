"""MCP server: exposes the same stock tools to any MCP client (Claude Desktop, Claude Code, IDEs).

Run:  python mcp_server.py            (stdio transport)
"""
from mcp.server.fastmcp import FastMCP
from app.database import init_db
from app.tools import TOOLS
import inspect

init_db()
mcp = FastMCP("indian-stock-analyst")

for fn in TOOLS:
    mcp.tool(name=fn.__name__, description=inspect.getdoc(fn))(fn)

if __name__ == "__main__":
    mcp.run()
