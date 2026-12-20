"""Compare model suggestions with the local SQL template for derived metrics."""

import os
import re
import time

import httpx
import sqlglot

from services import router

DERIVED = {"deliveryrate": "delivered", "cancelrate": "canceled", "itemprice": None}


def request_sql(prompt, deadline):
    if not os.getenv("OPENROUTER_API_KEY"):
        return None
    return router.complete(prompt, deadline, 360)


def proposal(p, expected, deadline):
    """Return a provider label and rejection reasons. The caller executes local SQL."""
    status = DERIVED[p.metric]
    target = (
        "AVG(CASE WHEN status = '" + status + "' THEN 100.0 ELSE 0.0 END)"
        if status
        else "AVG(cents)"
    )
    # Keep dates and state codes as placeholders in the prompt.
    skeleton = expected.replace(target, "<expression>")
    prompt = (
        "Return only one SQL statement. Preserve this skeleton including ? placeholders and replace <expression> with "
        + (
            f"AVG of CASE WHEN status equals '{status}' THEN 100.0 ELSE 0.0 END"
            if status
            else "AVG of cents"
        )
        + ". "
        + skeleton
    )
    errors = []
    for attempt in range(3):
        if deadline - time.monotonic() < 2:
            break
        try:
            draft = request_sql(prompt, deadline)
            if draft is None:
                break
            if (
                not isinstance(draft, str)
                or len(draft) > 1800
                or re.search(r";|--|/\*", draft)
            ):
                raise ValueError("INVALID_FORMAT")
            trees = sqlglot.parse(draft, read="postgres")
            if len(trees) != 1 or trees[0] != sqlglot.parse_one(
                expected, read="postgres"
            ):
                raise ValueError("METRIC_OR_SCOPE_MISMATCH")
            return "OpenRouter free · SQL matched", errors
        except router.Unavailable as error:
            errors.append(str(error))
            break
        except (httpx.HTTPError, KeyError, IndexError, TypeError):
            errors.append("PROVIDER_UNAVAILABLE")
            break
        except (ValueError, sqlglot.errors.SqlglotError) as e:
            code = (
                "METRIC_OR_SCOPE_MISMATCH"
                if str(e) == "METRIC_OR_SCOPE_MISMATCH"
                else "INVALID_FORMAT"
            )
            errors.append(code)
            prompt += (
                " Previous proposal rejected. "
                + code
                + ". Keep every clause and alias exactly as supplied."
            )
    return "Local formula · fallback", errors
