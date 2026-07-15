
import os
from mcp.server.fastmcp import FastMCP
from main import extract_article, analyze_articles

mcp = FastMCP("nta-tools", host="0.0.0.0", port=8002)

@mcp.tool()
def extract(url: str) -> dict:
    return extract_article(url)

@mcp.tool()
def analyze_trends(articles: list[str], top_k: int = 10) -> dict:
    return analyze_articles(articles, top_k)

if __name__ == "__main__":
    mcp.run(transport=os.getenv("MCP_TRANSPORT", "stdio"))
