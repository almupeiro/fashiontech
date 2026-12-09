"""RSS sources for the Fashion Brief. Single place to add, remove or disable a feed."""

USER_AGENT = "fashion-brief/0.1 (personal project; RSS reader)"
REQUEST_TIMEOUT_S = 15

FEEDS = [
    {
        "name": "FashionUnited",
        "url": "https://fashionunited.com/rss-news",
        "focus": "business, European brands",
        "enabled": True,
    },
    {
        "name": "WWD",
        "url": "https://wwd.com/feed/",
        "focus": "fashion business",
        "enabled": True,
    },
    {
        "name": "Hypebeast",
        "url": "https://hypebeast.com/feed",
        "focus": "launches, collaborations",
        "enabled": True,
    },
    {
        "name": "Highsnobiety",
        "url": "https://www.highsnobiety.com/feeds/rss",
        "focus": "launches, collaborations",
        "enabled": True,
    },
    {
        # Returns 403 to automated clients (checked 2026-12-07). We respect that
        # instead of pretending to be a browser.
        "name": "FashionNetwork",
        "url": "https://uk.fashionnetwork.com/rss/feed/fashionnetwork_uk.xml",
        "focus": "business, European edition",
        "enabled": False,
    },
]


def enabled_feeds():
    """Feeds the pipeline should read."""
    return [f for f in FEEDS if f["enabled"]]
