"""One free-only transport shared by planning, SQL and the live diagnostic."""

import os
import re
import sqlite3
import time

import httpx


class Unavailable(Exception):
    pass


def complete(prompt, deadline, tokens):
    from agents.planner import reserve

    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise Unavailable("Key missing")
    left = deadline - time.monotonic()
    if left < 1:
        raise Unavailable("Time limit")
    try:
        if not reserve():
            raise Unavailable("Local daily limit reached")
        with httpx.Client(trust_env=False, timeout=min(15, left)) as client:
            response = client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json={
                    "model": "openrouter/free",
                    "temperature": 0,
                    "max_tokens": tokens,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
        response.raise_for_status()
        payload = response.json()
        if "error" in payload:
            raise Unavailable("Provider returned an error")
        content = payload["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip() or len(content) > 4096:
            raise Unavailable("Invalid model response")
        match = re.fullmatch(
            r"```(?:json|sql)?\s*(.*?)\s*```", content.strip(), re.I | re.S
        )
        return match[1] if match else content.strip()
    except httpx.HTTPStatusError as e:
        raise Unavailable(
            {401: "Key rejected", 403: "Access denied", 429: "Provider rate limit"}.get(
                e.response.status_code, "HTTP " + str(e.response.status_code)
            )
        ) from None
    except httpx.TimeoutException:
        raise Unavailable("Provider timed out") from None
    except (
        httpx.HTTPError,
        ValueError,
        IndexError,
        KeyError,
        TypeError,
        sqlite3.Error,
        UnicodeError,
    ):
        raise Unavailable("Connection, quota store or response error") from None
