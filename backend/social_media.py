
"""
Free public-source social-media collector for AUFIS.

Sources:
- Bluesky public AppView searchPosts endpoint (no token required).
- Mastodon public hashtag timelines (availability depends on the
  configured instance and its public-preview settings).

Verification:
- VERIFIED: at least two distinct public accounts report flood-related
  conditions in the same named Chennai locality within the configured
  time window.
- PENDING: relevant report awaiting sufficient corroboration.
- REJECTED: irrelevant, stale, or future-dated report.

IMPORTANT:
VERIFIED is rule-based corroboration, NOT official confirmation.
A social-media report alone does not prove that a particular road is flooded.
"""

import hashlib
import html
import json
import re
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

import requests

from .config import (
    DATA_DIR,
    SOCIAL_COLLECTION_ENABLED,
    BLUESKY_PUBLIC_API,
    MASTODON_INSTANCE,
    SOCIAL_MAX_AGE_HOURS,
    SOCIAL_VERIFICATION_WINDOW_MIN,
    CHENNAI_NEIGHBORHOODS,
    SOCIAL_SEARCH_TERMS,
    MASTODON_HASHTAGS,
)


TIMEOUT_SECONDS = 15
USER_AGENT = "AUFIS-Chennai-Flood-Research/1.0 (academic prototype)"
FUTURE_TIME_TOLERANCE_MIN = 5

FLOOD_TERMS = (
    "flood",
    "flooded",
    "flooding",
    "waterlog",
    "water logged",
    "waterlogging",
    "water stagnation",
    "inundat",
    "submerged",
    "heavy rain",
    "rainwater",
    "road under water",
    "street under water",
    "water on road",
    "road flooded",
    "வெள்ளம்",
    "மழை",
    "தண்ணீர் தேக்கம்",
    "நீரில் மூழ்கி",
)

NEGATIVE_CONTEXT = (
    "throwback",
    "last year",
    "old video",
    "old footage",
    "2015 flood",
    "201 floods",
    "memory from",
    "anniversary",
    "historical flood",
)


class _HTMLText(HTMLParser):
    """Extract readable text from Mastodon HTML content."""

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def text(self):
        return " ".join(self.parts)


def strip_html(value):
    """Remove HTML tags safely from a Mastodon post."""

    parser = _HTMLText()

    try:
        parser.feed(value or "")
        parser.close()

        text = " ".join(parser.parts)
        return html.unescape(text).strip()

    except Exception:
        return re.sub(r"<[^>]+>", " ", value or "").strip()


def parse_datetime(value):
    """Convert supported timestamps into timezone-aware UTC datetimes."""

    if not value:
        return None

    try:
        result = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )

        if result.tzinfo is None:
            result = result.replace(tzinfo=timezone.utc)

        return result.astimezone(timezone.utc)

    except (TypeError, ValueError, OverflowError):
        return None


def _normalise_text(value):
    """Normalise text for locality matching and duplicate detection."""

    value = (value or "").lower()
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def _neighborhood_from_text(text):
    """
    Identify a supported Chennai locality mentioned in a post.

    Coordinates are approximate locality centroids, not exact road
    locations or GPS coordinates.
    """

    lowered = re.sub(
        r"[^a-z0-9\s]",
        " ",
        (text or "").lower()
    )

    lowered = re.sub(r"\s+", " ", lowered).strip()

    neighborhood_items = sorted(
        CHENNAI_NEIGHBORHOODS.items(),
        key=lambda item: len(str(item[0])),
        reverse=True
    )

    for name, coordinates in neighborhood_items:

        normalized_name = re.sub(
            r"[^a-z0-9\s]",
            " ",
            str(name).lower()
        )

        normalized_name = re.sub(
            r"\s+",
            " ",
            normalized_name
        ).strip()

        if not normalized_name:
            continue

        pattern = (
            r"(?<![a-z0-9])"
            + re.escape(normalized_name)
            + r"(?![a-z0-9])"
        )

        if re.search(pattern, lowered):

            try:
                lat, lon = coordinates
                return str(name), float(lat), float(lon)

            except (TypeError, ValueError):
                continue

    return None, None, None


def _is_flood_relevant(text):
    """Check whether a post contains flood-related terms."""

    lowered = (text or "").lower()

    return any(
        term in lowered
        for term in FLOOD_TERMS
    )


def _is_historical_or_stale(text):
    """Identify common historical-post indicators."""

    lowered = (text or "").lower()

    return any(
        term in lowered
        for term in NEGATIVE_CONTEXT
    )


def _make_deduplication_key(text, neighborhood):
    """
    Create a stable duplicate-detection key.

    Identical copied text in the same locality is conservatively treated
    as one report so copied posts do not inflate corroboration counts.
    """

    normalised = _normalise_text(text)

    digest_input = (
        normalised
        + "|"
        + str(neighborhood or "")
    )

    return hashlib.sha256(
        digest_input.encode("utf-8")
    ).hexdigest()


def _normalise_record(
    source,
    source_id,
    author,
    text,
    created_at,
    url,
):
    """Convert a public post into the common AUFIS report structure."""

    created = parse_datetime(created_at)

    text_clean = re.sub(
        r"\s+",
        " ",
        text or ""
    ).strip()

    neighborhood, latitude, longitude = (
        _neighborhood_from_text(text_clean)
    )

    relevant = _is_flood_relevant(text_clean)

    now = datetime.now(timezone.utc)

    age_hours = None

    if created:
        age_hours = (
            now - created
        ).total_seconds() / 3600

    if not relevant or _is_historical_or_stale(text_clean):

        status = "REJECTED"

        reason = (
            "Post does not describe a current flood or "
            "waterlogging report."
        )

    elif created is None:

        status = "PENDING"

        reason = (
            "Post timestamp is unavailable; freshness "
            "cannot be checked."
        )

    elif created > now + timedelta(
        minutes=FUTURE_TIME_TOLERANCE_MIN
    ):

        status = "REJECTED"

        reason = (
            "Post timestamp is in the future and cannot "
            "be accepted as current evidence."
        )

    elif age_hours is not None and age_hours > SOCIAL_MAX_AGE_HOURS:

        status = "REJECTED"

        reason = (
            "Post is older than the configured freshness window."
        )

    elif neighborhood is None:

        status = "PENDING"

        reason = (
            "No supported Chennai neighborhood could be identified."
        )

    else:

        status = "PENDING"

        reason = (
            "Relevant, recent, located report awaiting "
            "independent corroboration."
        )

    return {
        "source": str(source or ""),
        "source_id": str(source_id or ""),
        "author": str(author or "unknown"),
        "text": text_clean[:1500],
        "created_at": created.isoformat() if created else None,
        "url": str(url or ""),
        "neighborhood": neighborhood,
        "latitude": latitude,
        "longitude": longitude,
        "deduplication_key": _make_deduplication_key(
            text_clean,
            neighborhood
        ),
        "status": status,
        "verification_reason": reason,
        "independent_report_count": 1,
    }


def _bluesky_post_url(handle, uri):
    """Convert a Bluesky AT URI into a public browser URL."""

    try:
        parts = str(uri).split("/")

        if len(parts) >= 5:
            post_id = parts[-1]

            if handle and post_id:
                return (
                    "https://bsky.app/profile/"
                    + str(handle)
                    + "/post/"
                    + post_id
                )

    except (TypeError, IndexError):
        pass

    return str(uri or "")


def collect_bluesky():
    """
    Collect public flood-related posts from Bluesky.

    Network or API failures are logged and do not stop the main
    AUFIS data-refresh pipeline.
    """

    results = []

    endpoint = (
        BLUESKY_PUBLIC_API.rstrip("/")
        + "/xrpc/app.bsky.feed.searchPosts"
    )

    for term in SOCIAL_SEARCH_TERMS:

        try:

            response = requests.get(
                endpoint,
                params={
                    "q": term,
                    "limit": 50,
                    "sort": "latest",
                },
                headers={
                    "User-Agent": USER_AGENT,
                },
                timeout=TIMEOUT_SECONDS,
            )

            response.raise_for_status()

            payload = response.json()

            if not isinstance(payload, dict):
                continue

            posts = payload.get("posts", [])

            if not isinstance(posts, list):
                continue

            for post in posts:

                if not isinstance(post, dict):
                    continue

                record = post.get("record") or {}
                author_data = post.get("author") or {}

                if not isinstance(record, dict):
                    record = {}

                if not isinstance(author_data, dict):
                    author_data = {}

                text = record.get("text", "")

                uri = post.get("uri", "")

                handle = author_data.get(
                    "handle",
                    "unknown"
                )

                created = (
                    record.get("createdAt")
                    or post.get("indexedAt")
                )

                public_url = _bluesky_post_url(
                    handle,
                    uri
                )

                results.append(
                    _normalise_record(
                        source="bluesky",
                        source_id=uri,
                        author=handle,
                        text=text,
                        created_at=created,
                        url=public_url,
                    )
                )

        except requests.RequestException as exc:

            print(
                f"Bluesky collection warning for "
                f"'{term}': {exc}"
            )

        except (ValueError, TypeError, KeyError) as exc:

            print(
                f"Bluesky response parsing warning: {exc}"
            )

    return results


def _mastodon_author_identity(acct):
    """
    Build a Mastodon account identity.

    Include the configured instance domain when the API returns
    a local-only account name.
    """

    acct = str(acct or "unknown").strip().lower()

    if acct == "unknown":
        return acct

    if "@" in acct:
        return acct

    hostname = urlparse(
        MASTODON_INSTANCE
    ).hostname or "unknown-instance"

    return f"{acct}@{hostname}"


def collect_mastodon():
    """
    Collect public posts from configured Mastodon hashtags.

    Some Mastodon instances disable public hashtag timelines.
    Such failures are non-fatal.
    """

    results = []

    instance = MASTODON_INSTANCE.rstrip("/")

    for tag in MASTODON_HASHTAGS:

        endpoint = (
            instance
            + "/api/v1/timelines/tag/"
            + requests.utils.quote(str(tag), safe="")
        )

        try:

            response = requests.get(
                endpoint,
                params={
                    "limit": 40,
                },
                headers={
                    "User-Agent": USER_AGENT,
                },
                timeout=TIMEOUT_SECONDS,
            )

            response.raise_for_status()

            statuses = response.json()

            if not isinstance(statuses, list):
                continue

            for status in statuses:

                if not isinstance(status, dict):
                    continue

                # A boost/reblog wraps the original status.
                original = status.get("reblog") or status

                if not isinstance(original, dict):
                    continue

                account = original.get("account") or {}

                if not isinstance(account, dict):
                    account = {}

                text = strip_html(
                    original.get("content", "")
                )

                created = original.get("created_at")

                status_id = original.get("id", "")

                acct = _mastodon_author_identity(
                    account.get("acct", "unknown")
                )

                link = original.get("url", "")

                results.append(
                    _normalise_record(
                        source="mastodon",
                        source_id=status_id,
                        author=acct,
                        text=text,
                        created_at=created,
                        url=link,
                    )
                )

        except requests.RequestException as exc:

            print(
                f"Mastodon collection warning for "
                f"'#{tag}': {exc}"
            )

        except (ValueError, TypeError, KeyError) as exc:

            print(
                f"Mastodon response parsing warning: {exc}"
            )

    return results


def _deduplicate_reports(reports):
    """
    Remove repeated search results and copied posts.

    Exact copied text in the same locality is counted only once.
    This is deliberately conservative to avoid false corroboration.
    """

    deduplicated = {}

    for report in reports:

        if not isinstance(report, dict):
            continue

        key = report.get("deduplication_key")

        if not key:
            key = _make_deduplication_key(
                report.get("text", ""),
                report.get("neighborhood")
            )

        if key not in deduplicated:
            deduplicated[key] = report

    return list(deduplicated.values())


def verify_reports(reports):
    """
    Corroborate reports from distinct public accounts.

    Requirements:
    - Same named locality.
    - Within the configured verification time window.
    - At least two distinct account identities.

    Multiple posts by one account do not count as multiple independent
    accounts. This rule does not establish ground truth.
    """

    now = datetime.now(timezone.utc)

    reports = _deduplicate_reports(reports)

    recent_located = []

    # Re-evaluate eligible reports on every collection cycle.
    for report in reports:

        if report.get("status") == "REJECTED":
            continue

        if not report.get("neighborhood"):
            report["status"] = "PENDING"
            report["independent_report_count"] = 0
            report["verification_reason"] = (
                "A supported locality is required for corroboration."
            )
            continue

        created = parse_datetime(
            report.get("created_at")
        )

        if created is None:

            report["status"] = "PENDING"
            report["independent_report_count"] = 0
            report["verification_reason"] = (
                "Timestamp is unavailable; independent "
                "corroboration cannot be evaluated."
            )
            continue

        age = now - created

        if age < -timedelta(
            minutes=FUTURE_TIME_TOLERANCE_MIN
        ):

            report["status"] = "REJECTED"
            report["independent_report_count"] = 0
            report["verification_reason"] = (
                "Future-dated post rejected."
            )
            continue

        if age > timedelta(
            hours=SOCIAL_MAX_AGE_HOURS
        ):

            report["status"] = "REJECTED"
            report["independent_report_count"] = 0
            report["verification_reason"] = (
                "Post is outside the configured freshness window."
            )
            continue

        report["status"] = "PENDING"

        recent_located.append(
            (report, created)
        )

    window = timedelta(
        minutes=SOCIAL_VERIFICATION_WINDOW_MIN
    )

    for report, created in recent_located:

        corroborating_accounts = set()

        for other, other_created in recent_located:

            if (
                other.get("neighborhood")
                != report.get("neighborhood")
            ):
                continue

            if abs(created - other_created) > window:
                continue

            account = str(
                other.get("author", "unknown")
            ).strip().lower()

            if account and account != "unknown":
                corroborating_accounts.add(account)

        report["independent_report_count"] = len(
            corroborating_accounts
        )

        if len(corroborating_accounts) >= 2:

            report["status"] = "VERIFIED"

            report["verification_reason"] = (
                "At least two distinct public accounts reported "
                "flood-related conditions in the same named "
                "locality within the configured verification window. "
                "This is preliminary corroboration, not official "
                "flood confirmation."
            )

        else:

            report["status"] = "PENDING"

            report["verification_reason"] = (
                "Fewer than two distinct public accounts were found "
                "within the verification window. Further "
                "corroboration is required."
            )

    return reports


def _load_previous_reports(output_file):
    """
    Load the previous audit records.

    Recent reports are retained during temporary API outages, but
    their timestamps and verification status are re-evaluated.
    """

    if not output_file.exists():
        return []

    try:

        payload = json.loads(
            output_file.read_text(encoding="utf-8")
        )

        if not isinstance(payload, dict):
            return []

        reports = payload.get("reports", [])

        if not isinstance(reports, list):
            return []

        return [
            item for item in reports
            if isinstance(item, dict)
        ]

    except (OSError, ValueError, TypeError) as exc:

        print(
            f"Previous social-report file warning: {exc}"
        )

        return []


def _merge_reports(previous, current):
    """
    Merge previous and newly collected reports.

    Reports are keyed by source and source ID when possible.
    This prevents repeated collection cycles from duplicating
    the same public post in the audit file.
    """

    merged = {}

    for report in previous + current:

        if not isinstance(report, dict):
            continue

        source = str(report.get("source", ""))
        source_id = str(report.get("source_id", ""))

        if source_id:
            key = f"{source}|{source_id}"
        else:
            key = str(
                report.get("deduplication_key", "")
            )

        if not key:
            continue

        merged[key] = report

    return list(merged.values())


def collect_social_reports():
    """
    Collect public-source social reports and persist an audit file.

    Temporary source failures do not interrupt the main AUFIS
    flood-data refresh. Previously collected recent reports are
    retained and re-evaluated for freshness and corroboration.
    """

    if not SOCIAL_COLLECTION_ENABLED:
        print("Social-media collection is disabled.")
        return []

    DATA_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    output_file = DATA_DIR / "social_reports.json"
    temp_file = DATA_DIR / "social_reports.tmp"

    previous_reports = _load_previous_reports(
        output_file
    )

    new_reports = []

    # Collect from each source independently.
    try:

        new_reports.extend(
            collect_bluesky()
        )

    except Exception as exc:

        print(
            f"Unexpected Bluesky collector warning: {exc}"
        )

    try:

        new_reports.extend(
            collect_mastodon()
        )

    except Exception as exc:

        print(
            f"Unexpected Mastodon collector warning: {exc}"
        )

    # Retain recent previous reports if an API is temporarily unavailable.
    combined_reports = _merge_reports(
        previous_reports,
        new_reports
    )

    verified_reports = verify_reports(
        combined_reports
    )

    payload = {
        "collected_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "sources": [
            "Bluesky public search",
            f"Mastodon public tags ({MASTODON_INSTANCE})",
        ],

        "new_reports_collected": len(new_reports),

        "verification_note": (
            "VERIFIED means corroborated by distinct public accounts "
            "under this rule-based process. It is not official "
            "ground-truth confirmation and does not establish that "
            "a particular road is flooded."
        ),

        "location_note": (
            "Neighborhood coordinates are approximate locality "
            "centroids, not exact GPS positions."
        ),

        "reports": verified_reports,
    }

    try:

        temp_file.write_text(
            json.dumps(
                payload,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

        temp_file.replace(output_file)

    except OSError as exc:

        print(
            f"Social-media audit save warning: {exc}"
        )

        return verified_reports

    counts = {
        state: sum(
            1
            for item in verified_reports
            if item.get("status") == state
        )
        for state in (
            "VERIFIED",
            "PENDING",
            "REJECTED"
        )
    }

    print(
        "\nSocial-media collection summary:",
        counts
    )

    print(
        "New reports collected:",
        len(new_reports)
    )

    print(
        "Social-media audit file:",
        output_file
    )

    return verified_reports
