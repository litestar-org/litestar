"""Look up Litestar's current sponsors on GitHub Sponsors, OpenCollective and Polar."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any, NamedTuple

import click
import httpx2

if TYPE_CHECKING:
    from collections.abc import Iterator


class Sponsor(NamedTuple):
    name: str
    url: str | None
    monthly_cents: int


def _graphql(client: httpx2.Client, url: str, query: str, variables: dict[str, Any], **headers: str) -> Any:
    res = client.post(url, headers=headers, json={"query": query, "variables": variables})
    res.raise_for_status()
    payload = res.json()
    if errors := payload.get("errors"):
        raise RuntimeError(errors[0]["message"])
    return payload["data"]


# The lookups yield None for a sponsor who does not want to be named.


def _github(client: httpx2.Client, token: str | None) -> Iterator[Sponsor | None]:
    if not token:
        raise RuntimeError("no GitHub token")
    query = """
    query ($after: String) {
      organization(login: "litestar-org") {
        sponsorshipsAsMaintainer(first: 100, after: $after, includePrivate: true, activeOnly: true) {
          pageInfo { hasNextPage endCursor }
          nodes {
            privacyLevel
            tier { monthlyPriceInCents }
            sponsorEntity {
              ... on User { login name url }
              ... on Organization { login name url }
            }
          }
        }
      }
    }
    """
    after = None
    while True:
        data = _graphql(
            client, "https://api.github.com/graphql", query, {"after": after}, Authorization=f"Bearer {token}"
        )
        sponsorships = data["organization"]["sponsorshipsAsMaintainer"]
        for node in sponsorships["nodes"]:
            entity = node["sponsorEntity"]
            if node["privacyLevel"] != "PUBLIC" or not entity:
                yield None
                continue
            cents = node["tier"]["monthlyPriceInCents"] if node["tier"] else 0
            yield Sponsor(entity["name"] or entity["login"], entity["url"], cents)
        if not sponsorships["pageInfo"]["hasNextPage"]:
            return
        after = sponsorships["pageInfo"]["endCursor"]


def _opencollective(client: httpx2.Client) -> Iterator[Sponsor | None]:
    # ACTIVE orders are the running recurring contributions. They leave out the payouts of GitHub
    # Sponsors and Polar, which OpenCollective books as one-time contributions.
    query = """
    query ($offset: Int) {
      account(slug: "litestar") {
        orders(filter: INCOMING, status: [ACTIVE], limit: 100, offset: $offset) {
          totalCount
          nodes { frequency amount { valueInCents } fromAccount { name slug isIncognito } }
        }
      }
    }
    """
    offset = 0
    while True:
        data = _graphql(client, "https://api.opencollective.com/graphql/v2", query, {"offset": offset})
        orders = data["account"]["orders"]
        for node in orders["nodes"]:
            account = node["fromAccount"]
            # some incognito accounts only show by their name
            if account["isIncognito"] or account["name"] in {None, "", "Incognito"}:
                yield None
                continue
            cents = node["amount"]["valueInCents"] // (12 if node["frequency"] == "YEARLY" else 1)
            yield Sponsor(account["name"], f"https://opencollective.com/{account['slug']}", cents)
        offset += len(orders["nodes"])
        if not orders["nodes"] or offset >= orders["totalCount"]:
            return


def _polar(client: httpx2.Client, token: str | None) -> Iterator[Sponsor | None]:
    if not token:
        raise RuntimeError("POLAR_TOKEN is not set")
    page = 1
    while True:
        res = client.get(
            "https://api.polar.sh/v1/subscriptions/",
            headers={"Authorization": f"Bearer {token}"},
            params={"status": "active", "page": page, "limit": 100},
        )
        res.raise_for_status()
        data = res.json()
        for subscription in data["items"]:
            name = subscription["customer"]["name"]
            cents = subscription["amount"] // (12 if subscription["recurring_interval"] == "year" else 1)
            yield Sponsor(name, None, cents) if name else None
        if page >= data["pagination"]["max_page"]:
            return
        page += 1


def fetch_sponsors(gh_token: str | None) -> tuple[list[Sponsor], int]:
    """Return the named sponsors, highest contribution first, and the number of anonymous ones.

    A platform that cannot be read is left out and named on stderr.
    """
    found: list[Sponsor | None] = []
    with httpx2.Client(timeout=20) as client:
        for platform, sponsors in (
            ("GitHub Sponsors", _github(client, gh_token)),
            ("OpenCollective", _opencollective(client)),
            ("Polar", _polar(client, os.getenv("POLAR_TOKEN"))),
        ):
            try:
                found += list(sponsors)
            except Exception as exc:  # noqa: BLE001  # a release does not depend on a sponsor platform
                click.echo(f"⚠ sponsors on {platform} are missing from the release notes: {exc}", err=True)

    named: dict[str, Sponsor] = {}
    for sponsor in sorted(filter(None, found), key=lambda s: (-s.monthly_cents, s.name.lower())):
        named.setdefault(sponsor.name.lower(), sponsor)  # one entry for a sponsor on two platforms
    return list(named.values()), found.count(None)
