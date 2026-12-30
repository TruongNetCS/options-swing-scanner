import os
import re
import time
import requests
from scan_controls import record_request
import html
import unicodedata

from difflib import SequenceMatcher
from urllib.parse import urlsplit, urlunsplit

from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv


load_dotenv()

MASSIVE_API_KEY = os.getenv("MASSIVE_API_KEY")

COMPANY_NAMES = {
    "AAPL": ["Apple"],
    "MSFT": ["Microsoft"],
    "NVDA": ["Nvidia", "NVIDIA"],
    "AMD": ["AMD", "Advanced Micro Devices"],
    "AMZN": ["Amazon"],
    "META": ["Meta", "Facebook"],
    "GOOGL": ["Google", "Alphabet"],
    "AVGO": ["Broadcom"],
    "TSLA": ["Tesla"],
    "PLTR": ["Palantir"],
    "MU": ["Micron"],
    "NFLX": ["Netflix"],
    "CRM": ["Salesforce"],
    "ORCL": ["Oracle"],
    "QCOM": ["Qualcomm"]
}

# ==========================================
# NEWS RELEVANCE SETTINGS
# ==========================================

DESCRIPTION_PRIMARY_WINDOW = 240

# ==========================================
# FINAL NEWS SELECTION
# ==========================================

MAX_SELECTED_ARTICLES = 8
MAX_DIRECT_ARTICLES = 6

NEWS_SIMILARITY_THRESHOLD = 0.78
NEWS_TOKEN_OVERLAP_THRESHOLD = 0.72

NEWS_DEDUPE_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by",
    "for", "from", "has", "in", "is", "it", "of", "on", "or",
    "that", "the", "this", "to", "was", "were", "will", "with"
}

# ==========================================
# NEWS RELEVANCE HELPERS
# ==========================================

def clean_news_text(value):
    """Repair common feed mojibake and normalize whitespace."""

    if value is None:
        return ""

    cleaned = html.unescape(str(value))

    if any(marker in cleaned for marker in ("Ã", "Â", "â€", "ðŸ")):
        try:
            cleaned = cleaned.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass

    cleaned = unicodedata.normalize("NFKC", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _normalized_article_url(value):
    if not value:
        return ""

    try:
        parsed = urlsplit(str(value).strip())
    except ValueError:
        return ""

    return urlunsplit((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path.rstrip("/"),
        "",
        ""
    ))


def _normalized_title(value):
    return " ".join(
        re.findall(r"[a-z0-9]+", clean_news_text(value).lower())
    )


def _title_tokens(value):
    return {
        token
        for token in _normalized_title(value).split()
        if token not in NEWS_DEDUPE_STOP_WORDS
    }


def _articles_are_duplicates(first, second):
    first_url = _normalized_article_url(first.get("article_url"))
    second_url = _normalized_article_url(second.get("article_url"))

    if first_url and first_url == second_url:
        return True

    first_title = _normalized_title(first.get("title"))
    second_title = _normalized_title(second.get("title"))

    if not first_title or not second_title:
        return False

    if first_title == second_title:
        return True

    first_tokens = _title_tokens(first_title)
    second_tokens = _title_tokens(second_title)
    union = first_tokens | second_tokens

    if not union:
        return False

    token_overlap = len(first_tokens & second_tokens) / len(union)
    sequence_similarity = SequenceMatcher(
        None,
        first_title,
        second_title
    ).ratio()

    return (
        token_overlap >= NEWS_TOKEN_OVERLAP_THRESHOLD
        and sequence_similarity >= NEWS_SIMILARITY_THRESHOLD
    )


def deduplicate_news_articles(articles):
    """Keep the first/highest-priority copy of a repeated story."""

    unique_articles = []

    for article in articles:
        if any(
            _articles_are_duplicates(article, existing)
            for existing in unique_articles
        ):
            continue

        unique_articles.append(article)

    return unique_articles

def get_target_aliases(
    ticker
):
    """
    Return ticker + company-name aliases used
    when checking article relevance.
    """

    return [
        ticker,
        *COMPANY_NAMES.get(
            ticker,
            []
        )
    ]


def build_alias_pattern(
    alias
):
    """
    Match a ticker/company alias as its own
    token instead of as part of another word.

    Example:
    META should not match "metadata".
    """

    return (
        r"(?<![a-z0-9])"
        + re.escape(
            alias.lower()
        )
        + r"(?![a-z0-9])"
    )


def text_mentions_target(
    text,
    ticker
):
    """
    Return True when the text contains the
    ticker or one of the company's aliases.
    """

    if not text:

        return False


    text_lower = text.lower()


    for alias in get_target_aliases(
        ticker
    ):

        pattern = build_alias_pattern(
            alias
        )


        if re.search(
            pattern,
            text_lower
        ):

            return True


    return False

def get_first_target_mention_index(
    text,
    ticker
):
    """
    Return the character position of the
    target's first mention.

    None means the target does not appear.
    """

    if not text:

        return None


    text_lower = text.lower()

    match_positions = []


    for alias in get_target_aliases(
        ticker
    ):

        pattern = build_alias_pattern(
            alias
        )


        match = re.search(
            pattern,
            text_lower
        )


        if match:

            match_positions.append(
                match.start()
            )


    if not match_positions:

        return None


    return min(
        match_positions
    )

def classify_title_relevance(
    title,
    ticker
):
    """
    Determine whether the target company is
    a main subject of the headline or merely
    mentioned in it.

    Returns:
        DIRECT
        INDIRECT
        None
    """

    if not title:

        return None


    title_lower = title.lower()


    alias_patterns = [

        build_alias_pattern(
            alias
        )

        for alias
        in get_target_aliases(
            ticker
        )
    ]


    # ==========================================
    # TARGET NOT IN TITLE
    # ==========================================

    if not any(
        re.search(
            pattern,
            title_lower
        )
        for pattern
        in alias_patterns
    ):

        return None


    # ==========================================
    # CLEAR SECONDARY / EXCLUSION LANGUAGE
    # ==========================================

    # Examples:
    #
    # "It's not Apple..."
    # "rather than Microsoft..."
    #
    # The target matters to the comparison,
    # but is not the headline subject.

    secondary_prefixes = [
        r"\bnot\s+",
        r"\brather\s+than\s+",
        r"\binstead\s+of\s+",
        r"\bexcluding\s+"
    ]


    for alias_pattern in alias_patterns:

        for prefix in secondary_prefixes:

            if re.search(
                prefix
                + alias_pattern,
                title_lower
            ):

                return "INDIRECT"


    # ==========================================
    # TRUE VS / VERSUS COMPARISON
    # ==========================================

    # A headline such as:
    #
    # NFLX vs. GOOGL
    #
    # is genuinely centered on both companies.

    for alias_pattern in alias_patterns:

        if re.search(
            alias_pattern
            + r".{0,40}"
            + r"\b(?:vs\.?|versus)\b",
            title_lower
        ):

            return "DIRECT"


        if re.search(
            r"\b(?:vs\.?|versus)\b"
            + r".{0,40}"
            + alias_pattern,
            title_lower
        ):

            return "DIRECT"


    # ==========================================
    # TARGET STARTS MAIN HEADLINE / CLAUSE
    # ==========================================

    for alias_pattern in alias_patterns:

        # Examples:
        #
        # Nvidia Stock Soars...
        # Why Nvidia Stock...
        # Is Apple Still a Buy?
        # ...: Microsoft Announces...

        start_pattern = (
            r"(?:^|:\s*)"
            r"(?:why\s+|is\s+|can\s+|"
            r"should\s+)?"
            + alias_pattern
        )


        if re.search(
            start_pattern,
            title_lower
        ):

            return "DIRECT"


    # ==========================================
    # POSSESSIVE COMPANY HEADLINE
    # ==========================================

    for alias_pattern in alias_patterns:

        if re.search(
            alias_pattern
            + r"['’]s\b",
            title_lower
        ):

            return "DIRECT"


    # ==========================================
    # TARGET FOLLOWED BY COMPANY ACTION / DATA
    # ==========================================

    direct_after_words = (
        r"(?:"
        r"stock|shares|earnings|revenue|"
        r"profit|profits|guidance|forecast|"
        r"ceo|reports?|reported|announces?|"
        r"announced|launches?|launched|"
        r"unveils?|raises?|raised|cuts?|"
        r"cut|beats?|beat|misses?|missed|"
        r"surges?|surged|soars?|soared|"
        r"jumps?|jumped|rallies?|rallied|"
        r"falls?|fell|drops?|dropped|"
        r"slides?|slid|deal|acquisition"
        r")"
    )


    for alias_pattern in alias_patterns:

        if re.search(
            alias_pattern
            + r"(?:['’]s)?\s+"
            + direct_after_words,
            title_lower
        ):

            return "DIRECT"


    # ==========================================
    # ACTION DIRECTLY TARGETS COMPANY
    # ==========================================

    direct_before_words = (
        r"(?:"
        r"upgrades?|upgraded|"
        r"downgrades?|downgraded|"
        r"buys?|bought|"
        r"sells?|sold|"
        r"rates?|rated|"
        r"investigates?|investigating|"
        r"investigation\s+into|"
        r"probe\s+into|"
        r"probes?|"
        r"lawsuit\s+against|"
        r"sues?|suing|"
        r"charges?|charged|"
        r"settlement\s+with|"
        r"deal\s+with|"
        r"partnership\s+with|"
        r"about"
        r")"
    )


    for alias_pattern in alias_patterns:

        if re.search(
            direct_before_words
            + r"\s+(?:shares\s+of\s+)?"
            + alias_pattern,
            title_lower
        ):

            return "DIRECT"


    # ==========================================
    # TICKER IN PARENTHESES
    # ==========================================

    ticker_pattern = re.escape(
        ticker.lower()
    )


    if re.search(
        r"\("
        + ticker_pattern
        + r"\)",
        title_lower
    ):

        return "DIRECT"


    # ==========================================
    # TARGET IS PRESENT, BUT NOT MAIN SUBJECT
    # ==========================================

    return "INDIRECT"

def parse_publication_time(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})", value
    ):
        raise ValueError("Missing publication time")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Missing publication timezone")
    return parsed.astimezone(timezone.utc)


def get_recent_news(
    ticker,
    days_back=7,
    limit=10,
    *, now_utc=None, rejected=None
):
    """
    Get recent news for one ticker from Massive.
    """

    url = "https://api.massive.com/v2/reference/news"

    now_utc = now_utc or datetime.now(timezone.utc)
    start_date = (
        now_utc
        - timedelta(days=days_back)
    )

    start_date_string = start_date.strftime(
        "%Y-%m-%d"
    )

    # Fetch extra raw articles so relevance
    # filtering does not prevent us from
    # finding up to the requested number of
    # useful articles.

    raw_limit = max(
        limit * 3,
        30
    )

    params = {
        "ticker": ticker,
        "published_utc.gte": start_date_string,
        "order": "desc",
        "sort": "published_utc",
        "limit": raw_limit
    }

    headers = {
        "Authorization": f"Bearer {MASSIVE_API_KEY}"
    }

    max_retries = 5

    for _ in range(max_retries):

        record_request("Massive")
        response = requests.get(
            url,
            params=params,
            headers=headers,
            timeout=20
        )

        if response.status_code == 429:

            print(
                f"{ticker} news: rate limited. "
                f"Waiting 15 seconds..."
            )

            time.sleep(15)

            continue

        response.raise_for_status()

        data = response.json()

        if not isinstance(data, dict) or data.get("status") in ("ERROR", "NOT_AUTHORIZED"):
            raise RuntimeError("NEWS_PROVIDER_ERROR")
        results = data.get("results")
        if not isinstance(results, list):
            if data.get("count") == 0:
                return []
            raise RuntimeError("NEWS_INVALID_RESPONSE")

        articles = []

        for article in results:
            value = article.get("published_utc") if isinstance(article, dict) else None
            reason = None
            try:
                published = parse_publication_time(value)
                if published < start_date:
                    reason = "STALE"
                elif published > now_utc:
                    reason = "FUTURE"
            except (ValueError, OverflowError):
                reason = "MALFORMED" if value else "MISSING"
            if reason:
                if rejected is not None:
                    rejected[reason] = rejected.get(reason, 0) + 1
                continue

            publisher = article.get(
                "publisher",
                {}
            )

            title = clean_news_text(
                article.get("title", "")
            )

            description = clean_news_text(
                article.get("description", "")
            )

            tickers = article.get(
                "tickers",
                []
            )

            insights = article.get(
                "insights",
                []
            )

            # =====================================
            # DETERMINE ARTICLE RELEVANCE
            # =====================================

            title_match = (
                text_mentions_target(
                    title,
                    ticker
                )
            )

            description_match = (
                text_mentions_target(
                    description,
                    ticker
                )
            )

            description_mention_index = (
                get_first_target_mention_index(
                    description,
                    ticker
                )
            )


            description_primary_match = (
                description_mention_index
                is not None
                and
                description_mention_index
                < DESCRIPTION_PRIMARY_WINDOW
            )

            # The article must actually mention
            # the target in headline or description.
            #
            # Massive ticker tags by themselves are
            # not sufficient.

            if (
                    not title_match
                    and not description_match
            ):
                continue

            # =====================================
            # DIRECT VS INDIRECT
            # =====================================

            title_relevance = (
                classify_title_relevance(
                    title,
                    ticker
                )
            )

            # =====================================
            # DISCARD INCIDENTAL DESCRIPTION-ONLY
            # MENTIONS
            # =====================================

            # If the target is absent from the
            # headline and does not appear near
            # the beginning of the description,
            # treat it as incidental noise.
            #
            # Headline mentions are never removed
            # by this rule.

            if (
                title_relevance is None
                and not description_primary_match
            ):

                continue

            if title_relevance is not None:

                relevance_type = (
                    title_relevance
                )

            else:

                # Description-only references are
                # indirect by definition.

                relevance_type = (
                    "INDIRECT"
                )

            # =====================================
            # RELEVANCE SCORE
            # =====================================

            relevance_score = 0

            # A direct headline remains the
            # strongest signal.
            #
            # A secondary headline mention receives
            # less weight.

            if title_match:

                if (
                        relevance_type
                        == "DIRECT"
                ):

                    relevance_score += 5

                else:

                    relevance_score += 2

            # Description confirmation remains
            # meaningful for both classes.

            if description_match:
                relevance_score += 3

            # =====================================
            # MASSIVE TICKER METADATA
            # =====================================

            normalized_tickers = {

                str(
                    article_ticker
                ).upper()

                for article_ticker
                in tickers
            }

            if (
                    ticker.upper()
                    in normalized_tickers
            ):
                relevance_score += 1

            # =====================================
            # TICKER-SPECIFIC INSIGHT
            # =====================================

            for insight in insights:

                insight_ticker = str(
                    insight.get(
                        "ticker",
                        ""
                    )
                ).upper()

                if (
                        insight_ticker
                        == ticker.upper()
                ):
                    relevance_score += 2

                    break

            articles.append({
                "title": title,

                "description": description,

                "published_utc": article.get(
                    "published_utc",
                    ""
                ),

                "publisher": clean_news_text(
                    publisher.get("name", "")
                ),

                "article_url": article.get(
                    "article_url",
                    ""
                ),

                "tickers": tickers,

                "insights": insights,

                "relevance_score": relevance_score,

                "title_match": title_match,

                "description_match": description_match,

                "relevance_type": relevance_type
            })

        # Put DIRECT company articles first,
        # then sort by relevance score.

        articles.sort(
            key=lambda x: (
                x["relevance_type"] == "DIRECT",
                x["relevance_score"]
            ),
            reverse=True
        )

        articles = deduplicate_news_articles(
            articles
        )

        # =====================================
        # FINAL ARTICLE SELECTION
        # =====================================

        # Direct company news receives priority,
        # but cap it so one repeated event does
        # not dominate Claude's context.

        direct_articles = [
            article
            for article in articles
            if article[
                   "relevance_type"
               ] == "DIRECT"
        ]

        indirect_articles = [
            article
            for article in articles
            if article[
                   "relevance_type"
               ] == "INDIRECT"
        ]

        final_limit = min(
            limit,
            MAX_SELECTED_ARTICLES
        )

        selected_articles = (
            direct_articles[
                :MAX_DIRECT_ARTICLES
            ]
        )

        remaining_slots = max(
            0,
            final_limit
            - len(
                selected_articles
            )
        )

        selected_articles.extend(
            indirect_articles[
                :remaining_slots
            ]
        )

        return selected_articles

    print(
        f"{ticker} news: failed after "
        f"{max_retries} retries."
    )

    raise RuntimeError("NEWS_RATE_LIMITED")

if __name__ == "__main__":

    ticker = "MSFT"

    news = get_recent_news(
        ticker,
        days_back=7,
        limit=5
    )

    print()
    print(f"Recent news for {ticker}")
    print("=" * 60)

    for article in news:

        print()
        print(
            "Published:",
            article["published_utc"]
        )

        print(
            "Publisher:",
            article["publisher"]
        )

        print(
            f"[{article['relevance_type']}] "
            f"Score: {article['relevance_score']}"
        )

        print(
            "Title:",
            article["title"]
        )

        print(
            "Description:",
            article["description"]
        )
