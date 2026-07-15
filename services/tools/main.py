

import re
import time
from collections import Counter

import trafilatura
from fastapi import FastAPI
from pydantic import BaseModel, Field

app = FastAPI(title="nta-tools", version="1.0.0")

# ---------------------------------------------------------------- stopwords
STOPWORDS = set("""
a about above after again against all am an and any are aren't as at be because
been before being below between both but by can cannot could couldn't did didn't
do does doesn't doing don't down during each few for from further had hadn't has
hasn't have haven't having he he'd he'll he's her here here's hers herself him
himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself
let's me more most mustn't my myself no nor not of off on once only or other
ought our ours ourselves out over own same shan't she she'd she'll she's should
shouldn't so some such than that that's the their theirs them themselves then
there there's these they they'd they'll they're they've this those through to too
under until up very was wasn't we we'd we'll we're we've were weren't what what's
when when's where where's which while who who's whom why why's with won't would
wouldn't you you'd you'll you're you've your yours yourself yourselves
new says said say will just also amid among via like get gets one two three
year years today week month day
""".split())

TOKEN_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9\-]{2,}")


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text) if t.lower() not in STOPWORDS]


def analyze_articles(articles: list[str], top_k: int = 10) -> dict:

    t0 = time.perf_counter()
    uni, bi = Counter(), Counter()
    for art in articles:
        toks = tokenize(art or "")
        uni.update(set(toks))
        bi.update({f"{a} {b}" for a, b in zip(toks, toks[1:])})
    # keep bigrams that appear in >=2 articles, then fill with unigrams
    trends = [{"term": t, "count": c} for t, c in bi.most_common(top_k) if c >= 2]
    seen_words = {w for tr in trends for w in tr["term"].split()}
    for t, c in uni.most_common(top_k * 2):
        if len(trends) >= top_k:
            break
        if t not in seen_words:
            trends.append({"term": t, "count": c})
    trends.sort(key=lambda x: -x["count"])
    return {
        "ok": True,
        "total_articles": len(articles),
        "trends": trends[:top_k],
        "analyze_ms": round((time.perf_counter() - t0) * 1000, 2),
    }


def extract_article(url: str) -> dict:
    
    t0 = time.perf_counter()
    downloaded = trafilatura.fetch_url(url)
    if downloaded is None:
        return {"ok": False, "error": f"could not fetch {url}", "url": url,
                "extract_ms": round((time.perf_counter() - t0) * 1000, 2)}
    text = trafilatura.extract(downloaded, include_comments=False, include_tables=False)
    meta = trafilatura.extract_metadata(downloaded)
    if not text:
        return {"ok": False, "error": "no extractable article body", "url": url,
                "extract_ms": round((time.perf_counter() - t0) * 1000, 2)}
    return {
        "ok": True,
        "url": url,
        "title": (meta.title if meta else None) or "",
        "source": (meta.sitename if meta else None) or "",
        "text": text[:8000],  # cap so a 1B-param context isn't blown up
        "word_count": len(text.split()),
        "extract_ms": round((time.perf_counter() - t0) * 1000, 2),
    }


# ---------------------------------------------------------------- API models
class ExtractIn(BaseModel):
    url: str


class AnalyzeIn(BaseModel):
    articles: list[str] | None = None
    articles_text: str | None = Field(None, description="Newline-separated titles")
    top_k: int = 10


# ---------------------------------------------------------------- routes
@app.get("/health")
def health():
    return {"status": "ok", "service": "nta-tools"}


@app.post("/extract")
def extract(inp: ExtractIn):
    return extract_article(inp.url)


@app.post("/analyze")
def analyze(inp: AnalyzeIn):
    import re as _re
    arts = inp.articles or [s.strip() for s in _re.split(r"[;\n]", inp.articles_text or "") if s.strip()]
    return analyze_articles(arts, inp.top_k)