"""Revise an enriched reading from a reviewer's note.

This uses a text model. Figure interpretation stays on its own vision model.
"""

from __future__ import annotations

import httpx

from app.interpret import load_api_key

MODELS = (
    "baidu/ernie-5.5-flash-preview:free",
    "nvidia/nemotron-3.5-lightning:free",
    "liquid/lfm-3-1.7b:free",
    "recursive/flint-v1.0:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "google/gemma-4-26b-a4b-it:free",
    "openrouter/free",
)
_URL = "https://openrouter.ai/api/v1/chat/completions"


class RevisionError(RuntimeError):
    """The enriched reading is unchanged."""


def revise_reading(text: str, note: str, api_key: str | None = None) -> str:
    """Return the enriched reading rewritten to address the note."""
    key = load_api_key() if api_key is None else api_key.strip()
    if not key:
        raise RevisionError("OPENROUTER_API_KEY is not set.")
    prompt = _prompt(text, note)
    response = None
    for model in MODELS:
        response = httpx.post(
            _URL,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            json={"model": model, "messages": [{"role": "user", "content": prompt}]},
            timeout=90,
        )
        if response.status_code == 429:
            continue
        break
    assert response is not None
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    if isinstance(content, list):
        content = " ".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    revised = " ".join(str(content).split())
    if not revised:
        raise RevisionError("The model returned an empty reading.")
    return revised


def _prompt(text: str, note: str) -> str:
    return (
        "Enriched reading:\n"
        f"{text}\n\n"
        "Reviewer note:\n"
        f"{note}\n\n"
        "Revise the enriched reading so it addresses the note. "
        "One paragraph. Do not add a rule the reading and the note do not already state. "
        "Return only the revised reading."
    )
