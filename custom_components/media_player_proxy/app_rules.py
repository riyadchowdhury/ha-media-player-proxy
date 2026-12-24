"""Per-app behaviour for Apple TV sources (no Home Assistant imports).

Supporting a new app is one entry in ``RULES``.
"""

from dataclasses import dataclass
from typing import Any

# An untitled item shorter than this is a menu preview, not something to show.
MENU_PREVIEW_MAX_SECONDS = 240


@dataclass(frozen=True)
class AppRule:
    """How to present one app.

    Attributes:
        name: Value of the ``app_rule`` debug attribute.
        app_ids: Apple TV app identifiers the rule applies to.
        app_title: Always show the app name instead of a title.
        gate: Use the app's own artwork if it passes the quality gate.
        lookups: Run the TMDB and Plex lookups.
        asset: Bundled image to use when nothing better applies.

    """

    name: str
    app_ids: tuple[str, ...] = ()
    app_title: bool = False
    gate: bool = True
    lookups: bool = True
    asset: str | None = None


RULES = (
    AppRule(
        "netflix",
        ("com.netflix.Netflix",),
        app_title=True,
        gate=False,
        lookups=False,
        asset="netflix.jpg",
    ),
    AppRule("hbo_max", ("com.wbd.stream",)),
    AppRule(
        "youtube",
        ("com.google.ios.youtube",),
        gate=False,
        lookups=False,
        asset="youtube.jpg",
    ),
    AppRule("plex", ("com.plexapp.plex",)),
    AppRule("paramount_plus", ("com.cbsvideo.app",)),
    AppRule("disney_plus", ("com.disney.disneyplus",)),
    AppRule("prime_video", ("com.amazon.aiv.AIVApp",)),
    AppRule(
        "apple_tv_app",
        ("com.apple.TVWatchList", "com.apple.TVMovies", "com.apple.TVShows"),
    ),
)
GENERIC_RULE = AppRule("generic", lookups=False, asset="apple_tv.jpg")

_BY_APP_ID = {app_id: rule for rule in RULES for app_id in rule.app_ids}


def match_rule(app_id: str | None) -> AppRule:
    """Return the rule for an app, falling back to the generic one."""
    return _BY_APP_ID.get(app_id or "", GENERIC_RULE)


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def resolve_title(
    title: Any, artist: Any, app_name: Any, rule: AppRule | None = None
) -> tuple[str | None, str | None]:
    """Return (title to show, title_source).

    An ``app_name`` title is a placeholder that must never be searched for.
    """
    if not (rule and rule.app_title):
        if found := _text(title):
            return found, "native"
        if found := _text(artist):
            return found, "artist"
    if found := _text(app_name) or (
        rule.name.title() if rule and rule.app_title else None
    ):
        return found, "app_name"
    return None, None


def is_menu_preview(duration: Any, title: Any, artist: Any) -> bool:
    """Return whether an Apple TV item is an app's menu preview.

    A missing (or zero) duration never counts: some apps report none at all.
    """
    if _text(title) or _text(artist):
        return False
    try:
        return 0 < float(duration) < MENU_PREVIEW_MAX_SECONDS
    except (TypeError, ValueError):
        return False
