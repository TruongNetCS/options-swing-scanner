# Alpaca Basic excludes the latest 15 minutes. Allow five more for publication.
ALPACA_HISTORY_DELAY_MINUTES = 20
DAILY_BATCH_SIZE = 50
ALPACA_REQUESTS_PER_MINUTE = 180  # Headroom below Basic's 200.

# Per scan, shared by catalyst and volume. None disables a limit, 0 blocks
# paid calls. The token threshold is checked between responses (soft limit).
CLAUDE_MAX_CALLS = None
CLAUDE_TOKEN_THRESHOLD = None

TICKERS = [
    "AAPL",
    "MSFT",
    "NVDA",
    "AMD",
    "AMZN",
    "META",
    "GOOGL",
    "AVGO",
    "TSLA",
    "PLTR",
    "MU",
    "NFLX",
    "CRM",
    "ORCL",
    "QCOM"
]

MIN_TECHNICAL_SCORE_FOR_CATALYST = 75
NEWS_LOOKBACK_DAYS = 7
NEWS_ARTICLE_LIMIT = 10
