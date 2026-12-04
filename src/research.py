"""Fact research — grounds scripts in REAL, verifiable facts (anti-hallucination).

Before a word of narration is written, we pull actual facts about the topic so
the script can use specific, lesser-known, TRUE details instead of the LLM's
vague memory. Primary source is Wikipedia (excellent for company histories,
business case studies, inventions, and history) — free, no API key, and citable.
An optional DuckDuckGo pass adds recent facts when the `ddgs` package is present.

Returns clean fact text + source URLs. The script writer is then forbidden from
inventing any specific not present in this text.
"""
from __future__ import annotations

import re
import time

import requests

# Wikipedia requires a descriptive User-Agent.
_UA = {"User-Agent": "faceless-youtube/0.1 (educational Shorts; contact: creator)"}
_WIKI_API = "https://en.wikipedia.org/w/api.php"
TIMEOUT = 30

_FRAMING = re.compile(
    r"(?i)^(how|why|the rise and fall of|the rise of|the fall of|the story of|"
    r"the truth about|the secret history of|inside|what happened to)\s+"
)
_TRAILING = re.compile(
    r"(?i)\s+(went from .*|explained|story ?time?|full story|in \d+ minutes?|"
    r"#\w+).*$"
)


_ALIASES = [
    (r"\bGTA\s*(6|VI)\b", "Grand Theft Auto VI"),
    (r"\bGTA\s*(5|V)\b", "Grand Theft Auto V"),
    (r"\bGTA\s*(4|IV)\b", "Grand Theft Auto IV"),
    (r"\bGTA\s*(3|III)\b", "Grand Theft Auto III"),
    (r"\bGTA\s+San Andreas\b", "Grand Theft Auto: San Andreas"),
    (r"\bGTA\s+Vice City\b", "Grand Theft Auto: Vice City"),
    (r"\bGTA\s+Online\b", "Grand Theft Auto Online"),
    (r"\bGTA\b", "Grand Theft Auto"),
    (r"\bRDR\s*2\b", "Red Dead Redemption 2"),
]


def _clean_query(title: str) -> str:
    """Turn a video title into a good encyclopedia search query (the entity)."""
    t = re.sub(r"#\w+", "", title).strip()
    for pat, full in _ALIASES:
        t = re.sub(pat, full, t, flags=re.I)
    t = _FRAMING.sub("", t)
    t = _TRAILING.sub("", t)
    return t.strip(" .-") or title


# Function words that never carry the subject; the entity is the first word
# after these. Deliberately small so we don't strip a real entity.
_FUNC = {"the", "a", "an", "of", "to", "and", "why", "how", "for", "in", "on",
         "is", "was", "from", "with", "that", "this", "it", "its", "did", "do",
         "really", "story", "behind", "inside", "who", "what", "when", "s",
         "got", "his", "her", "their", "has", "have", "had", "been", "explained",
         "actually", "get", "gets", "make", "made", "about",
         # framing nouns: they lead the title but are never the subject, so
         # leaving them in made _entity() search for "Origin"/"History"
         "origin", "origins", "history", "rise", "fall", "secret", "secrets",
         "truth", "real", "meaning", "facts", "fact", "explained", "guide"}


def _entity(query: str) -> str:
    """The primary subject token — the first significant word of the query.

    For an entity-led title ('Airbnb Survived Its Near Collapse') this is the
    company/person/thing ('Airbnb'), which we then require the matched Wikipedia
    page to actually be about — so a hot but unrelated article can't hijack it.
    """
    for w in re.findall(r"[A-Za-z0-9']+", query):
        base = w.split("'")[0]  # drop possessive: Nokia's -> Nokia
        if len(base) > 2 and base.lower() not in _FUNC:
            return base
    return query.strip()


# --------------------------------------------------------------------------
# Wikipedia
# --------------------------------------------------------------------------
def _wiki_search(query: str, limit: int = 5) -> list[str]:
    # Retry throttling: a silent failure here used to look like "no page
    # matched" and skipped perfectly good topics.
    for attempt in range(3):
        r = requests.get(_WIKI_API, headers=_UA, timeout=TIMEOUT, params={
            "action": "query", "list": "search", "srsearch": query,
            "srlimit": limit, "format": "json",
        })
        if r.status_code == 429 or r.status_code >= 500:
            wait = float(r.headers.get("retry-after", 0) or 0) or 5 * (attempt + 1)
            print(f"[research] wikipedia search throttled, waiting {wait:.0f}s")
            time.sleep(min(wait, 30))
            continue
        break
    r.raise_for_status()
    hits = r.json().get("query", {}).get("search", [])
    return [h["title"] for h in hits]


def _singular(w: str) -> str:
    """Crude plural folding so 'Honey Badgers' matches the page 'Honey badger'."""
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("ches", "shes", "sses", "xes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def _tokens(text: str) -> set[str]:
    """Significant lowercase tokens, keeping hyphenated names whole as well."""
    out = set()
    for w in re.findall(r"[A-Za-z0-9'\-]+", text.lower()):
        w = w.split("'")[0].strip("-")
        if not w or w in _FUNC or len(w) < 1:
            continue
        out.add(_singular(w))
        if "-" in w:                       # spider-man -> also spider, man
            out.update(p for p in w.split("-") if len(p) > 2 and p not in _FUNC)
    return out


def _best_page(query: str, entity: str) -> str | None:
    """Pick the search hit that genuinely covers the query's subject.

    The old rule (page title merely CONTAINS the first significant word) let
    generic articles hijack specific topics: 'The Death of Ultimate Spider-Man'
    matched the article *Death*, 'Aaron Davis the Prowler' matched *Aaron* the
    biblical priest, and 'Spider-Man 2099' matched *Marvel's Spider-Man*.

    Instead require the candidate title to cover a real share of the query's
    distinctive tokens (and at least two of them), so a one-word generic match
    can no longer win. Returns None when nothing qualifies — the caller then
    keeps the script general rather than confidently off-topic.
    """
    q_tok = _tokens(query)
    if not q_tok:
        return None
    # Distinctive tokens (years, model numbers, unusual names) must survive into
    # the match: without this, 'Spider-Man 2099' happily matched the generic
    # article "Marvel's Spider-Man" on the shared word 'spider'.
    def _concepts(toks: set[str]) -> set[str]:
        """Collapse hyphen expansions so 'spider-man'+'spider'+'man' counts once.

        Without this, "Spider-Man 2099" looked like a 3-token match for the
        generic article "Marvel's Spider-Man" and beat the real subject.
        """
        parts = {p for t in toks if "-" in t for p in t.split("-")}
        return {t for t in toks if t not in parts} or toks

    best, best_score, best_shared = None, 0.0, 0
    for q in (query, entity):
        try:
            candidates = _wiki_search(q)
        except Exception:  # noqa: BLE001 - search flakiness must not kill a run
            continue
        for title in candidates:
            t_tok = _tokens(title)
            if not t_tok:
                continue
            shared = _concepts(q_tok & t_tok)
            # Require two distinct concepts. Relaxing this to allow single-concept
            # matches was tried and made things worse: short generic pages score a
            # perfect 1.0 and win ("Green" beat "Green Goblin"). A miss here is
            # safe — the script just stays general instead of citing a wrong page.
            if len(shared) < 2:
                continue
            # Score by how much of the PAGE is on-topic, so a short exact title
            # ("Miles Morales") beats a long tangential one.
            score = len(shared) / len(_concepts(t_tok))
            if (score, len(shared)) > (best_score, best_shared):
                best, best_score, best_shared = title, score, len(shared)
        if best_score >= 0.5:
            return best
    return best if best_score >= 0.5 else None


def _focus(text: str, max_chars: int, focus: str | None, page_title: str) -> str:
    """Keep the lead, then the paragraphs most about the video's own angle.

    Taking only the first max_chars meant every GTA VI Short was written from
    the same introduction. Concepts that are just the page's name ('grand',
    'theft', 'auto') don't count, so 'the GTA VI leak' pulls the leak section.
    """
    if not focus or len(text) <= max_chars:
        return text[:max_chars]
    want = _concept_set(focus) - _concept_set(page_title)
    if not want:
        return text[:max_chars]
    paras = [p.strip() for p in re.split(r"\n+", text) if len(p.strip()) > 60
             and not p.strip().startswith("=")]
    if not paras:
        return text[:max_chars]
    lead = paras[0][:900]
    scored = []
    for i, p in enumerate(paras[1:], 1):
        low = p.lower()
        hits = sum(1 for c in want if _mentions(low, c))
        if hits:
            scored.append((-hits, i, p))
    if not scored:
        return text[:max_chars]
    picked, size = [], len(lead)
    for _, i, p in sorted(scored):
        if size + len(p) + 2 > max_chars:
            p = p[: max(0, max_chars - size - 2)]
        if len(p) < 80:
            break
        picked.append((i, p))
        size += len(p) + 2
    return "\n\n".join([lead] + [p for _, p in sorted(picked)])


def _wiki_extract(page_title: str, max_chars: int,
                  focus: str | None = None) -> tuple[str, str] | None:
    params = {
        "action": "query", "prop": "extracts|info", "explaintext": 1,
        "redirects": 1, "inprop": "url", "titles": page_title, "format": "json",
    }
    # Wikipedia throttles bursts with 429. Losing the extract is not harmless:
    # the script then runs UNGROUNDED and the model invents plausible lore, so
    # it is worth waiting rather than silently dropping the facts.
    for attempt in range(3):
        r = requests.get(_WIKI_API, headers=_UA, timeout=TIMEOUT, params=params)
        if r.status_code == 429:
            wait = float(r.headers.get("retry-after", 0)) or 5 * (attempt + 1)
            print(f"[research] wikipedia throttled, waiting {wait:.0f}s")
            time.sleep(wait)
            continue
        break
    r.raise_for_status()
    pages = r.json().get("query", {}).get("pages", {})
    for _, page in pages.items():
        extract = page.get("extract")
        if extract and len(extract) > 120:
            url = page.get("fullurl") or (
                "https://en.wikipedia.org/wiki/" + page["title"].replace(" ", "_"))
            # drop reference/see-also tail sections to keep it factual prose
            extract = re.split(r"\n==+ ?(References|See also|External links|"
                               r"Further reading|Notes) ?==+", extract)[0]
            return _focus(extract, max_chars, focus, page["title"]).strip(), url
    return None


def _concept_set(text: str) -> set[str]:
    toks = _tokens(text)
    parts = {p for t in toks if "-" in t for p in t.split("-")}
    return {t for t in toks if t not in parts} or toks


def _mentions(body: str, concept: str) -> bool:
    """Does the article text mention this concept? Uses a 5-letter stem for
    long words so 'acquisition' matches 'acquired' and 'drifting' 'drift'."""
    c = concept.lower()
    stem = c[:5] if len(c) >= 7 else c
    return re.search(r"\b" + re.escape(stem), body) is not None


def _verified_fallback(query: str, entity: str, max_chars: int):
    """Second chance when no page TITLE covers two query concepts.

    Single-subject pages ('Moon', 'Instagram', 'Malaysia Airlines Flight 370')
    were always rejected by the two-concept title rule, which stopped the whole
    channel publishing. Here a top search hit is accepted only if its title
    shares at least one concept with the query AND its article text mentions
    at least two query concepts (or every concept, when the query has fewer).
    A generic hijack like 'Death' for 'The Death of Ultimate Spider-Man' still
    fails because the Death article never mentions 'ultimate' or 'spider'.
    """
    q_con = _concept_set(query)
    if not q_con:
        return None
    need = min(2, len(q_con))
    seen = set()
    for q in (query, entity):
        try:
            candidates = _wiki_search(q, limit=3)
        except Exception:  # noqa: BLE001
            continue
        for title in candidates:
            if title in seen:
                continue
            seen.add(title)
            if not (_concept_set(title) & q_con):
                continue
            try:
                got = _wiki_extract(title, max_chars, focus=query)
            except Exception:  # noqa: BLE001
                continue
            if not got:
                continue
            body = (title + " " + got[0]).lower()
            hits = [c for c in q_con if _mentions(body, c)]
            if len(hits) >= need:
                print(f"[research] fallback matched {title!r} "
                      f"(mentions {', '.join(sorted(hits))})")
                return got
    return None


# --------------------------------------------------------------------------
# DuckDuckGo (optional, only if `ddgs` installed) — adds recent facts
# --------------------------------------------------------------------------
def _ddg_snippets(query: str, n: int = 4) -> tuple[str, list[str]]:
    try:
        from ddgs import DDGS  # optional dependency
    except Exception:
        try:
            from duckduckgo_search import DDGS  # older package name
        except Exception:
            return "", []
    try:
        text, sources = [], []
        with DDGS() as ddg:
            for hit in ddg.text(query, max_results=n):
                body = (hit.get("body") or "").strip()
                if body:
                    text.append(body)
                    if hit.get("href"):
                        sources.append(hit["href"])
        return "\n".join(text), sources
    except Exception:
        return "", []


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def research(title: str, max_chars: int = 3500) -> dict:
    """Return {'facts': str, 'sources': [url], 'found': bool} for a topic."""
    query = _clean_query(title)
    entity = _entity(query)
    facts_parts, sources = [], []
    wiki_ok = False

    # 1) Wikipedia (primary, reliable) — validated against the entity so a
    #    trending-but-unrelated article can't hijack a phrase-y title.
    try:
        page = _best_page(query, entity)
        if page:
            got = _wiki_extract(page, max_chars, focus=query)
            if got:
                facts_parts.append(got[0])
                sources.append(got[1])
                wiki_ok = True
        else:
            got = _verified_fallback(query, entity, max_chars)
            if got:
                facts_parts.append(got[0])
                sources.append(got[1])
                wiki_ok = True
            else:
                print(f"[research] no Wikipedia page matched entity {entity!r} "
                      f"for query {query!r}; staying general")
    except Exception as e:  # noqa: BLE001
        print(f"[research] wikipedia failed: {e}")

    # 2) DuckDuckGo (optional augment for recency) — only when the topic is
    #    unambiguous (wiki matched), so we don't pull random web text.
    if wiki_ok:
        ddg_text, ddg_sources = _ddg_snippets(query)
        if ddg_text:
            facts_parts.append("Additional web notes:\n" + ddg_text)
            sources.extend(ddg_sources[:3])

    facts = "\n\n".join(facts_parts).strip()
    found = len(facts) > 150
    if found:
        print(f"[research] '{query}' -> {len(facts)} chars from {len(sources)} source(s)")
    else:
        print(f"[research] '{query}' -> no solid facts found; script stays general")
    return {"facts": facts, "sources": sources, "found": found, "query": query}
