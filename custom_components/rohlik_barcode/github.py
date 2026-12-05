"""Creating the sharing issue on GitHub with the household's token."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import GITHUB_API_URL, GITHUB_TIMEOUT, USER_AGENT

_LOGGER = logging.getLogger(__name__)


class GitHubError(Exception):
    """GitHub didn't create the issue."""

    def __init__(self, message: str, *, auth: bool = False) -> None:
        super().__init__(message)
        # The token was refused: retrying won't help until it is changed.
        self.auth = auth


@dataclass(frozen=True, slots=True)
class CreatedIssue:
    """An issue GitHub created."""

    number: int
    url: str


def _headers(token: str) -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }


async def _request(
    hass: HomeAssistant, method: str, url: str, token: str, json: dict[str, Any] | None = None
) -> dict[str, Any]:
    session = async_get_clientsession(hass)
    try:
        async with session.request(
            method,
            url,
            headers=_headers(token),
            json=json,
            timeout=aiohttp.ClientTimeout(total=GITHUB_TIMEOUT),
        ) as response:
            rate_limited = response.status == 429 or (
                response.status == 403
                and (
                    "retry-after" in response.headers
                    or response.headers.get("x-ratelimit-remaining") == "0"
                )
            )
            if rate_limited:
                raise GitHubError("GitHub is limiting requests; try again later")
            if response.status in (401, 403, 404):
                # 404: a token without access to the repository sees it as missing.
                raise GitHubError(f"GitHub refused the token (HTTP {response.status})", auth=True)
            if response.status >= 400:
                raise GitHubError(f"GitHub answered HTTP {response.status}")
            data = await response.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise GitHubError(f"GitHub could not be reached: {err}") from err
    if not isinstance(data, dict):
        raise GitHubError("GitHub sent an unexpected answer")
    return data


async def async_check_token(hass: HomeAssistant, token: str) -> None:
    """Raise GitHubError unless the token works with the repository."""
    await _request(hass, "GET", GITHUB_API_URL, token)


async def async_create_issue(
    hass: HomeAssistant, token: str, title: str, body: str, labels: list[str]
) -> CreatedIssue:
    """Create an issue in the repository, under the token's account.

    GitHub drops the labels for accounts that can't label issues there; the
    repository's check adds them for issues that look like the form.
    """
    data = await _request(
        hass, "POST", f"{GITHUB_API_URL}/issues", token, {"title": title, "body": body, "labels": labels}
    )
    number, url = data.get("number"), data.get("html_url")
    if not isinstance(number, int) or not isinstance(url, str):
        raise GitHubError("GitHub sent an unexpected answer")
    _LOGGER.debug("Created issue #%s", number)
    return CreatedIssue(number, url)
