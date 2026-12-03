"""Interpret a principle whose body is a figure.

The model sees the figure and the principle wording, and returns one paragraph
about what the figure shows. It is not asked to add a rule.
"""

from __future__ import annotations

import base64
import os
import time
from pathlib import Path

import httpx

from app.figures import PreparedFigure
from app.schemas import EnrichedReading

MODEL = "nvidia/nemotron-3.5-super-vl:free"
_URL = "https://openrouter.ai/api/v1/chat/completions"


class InterpretationError(RuntimeError):
    """The figure is still available; only the interpretation is missing."""


def interpret_figure_readings(
    readings: list[EnrichedReading],
    figures: dict[int, PreparedFigure],
) -> list[EnrichedReading]:
    """Fill the enriched reading of each figure principle with an interpretation."""
    if not figures:
        return readings
    updated: list[EnrichedReading] = []
    for reading in readings:
        figure = figures.get(reading.order)
        if figure is None:
            updated.append(reading)
            continue
        try:
            text = interpret_figure(reading.wording, figure.png)
        except InterpretationError as exc:
            text = f"The figure could not be interpreted. {exc}"
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                text = (
                    "The figure could not be interpreted. "
                    "The free model is temporarily rate-limited; read the deck again in a moment."
                )
            else:
                text = (
                    "The figure could not be interpreted "
                    f"(the model responded {exc.response.status_code})."
                )
        except httpx.HTTPError:
            text = "The figure could not be interpreted (the model did not respond)."
        updated.append(
            reading.model_copy(update={"figure": figure.view, "interpretation": text})
        )
    return updated


def interpret_figure(wording: str, png: bytes, api_key: str | None = None) -> str:
    """Ask the vision model what the figure shows."""
    key = load_api_key() if api_key is None else api_key.strip()
    if not key:
        raise InterpretationError("OPENROUTER_API_KEY is not set.")
    encoded = base64.b64encode(png).decode("ascii")
    body = {
        "model": MODEL,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _prompt(wording)},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{encoded}"},
                    },
                ],
            }
        ],
    }
    response = None
    for attempt in (1, 2):
        response = httpx.post(
            _URL,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=90,
        )
        if response.status_code == 429 and attempt == 1:
            time.sleep(4)
            continue
        break
    assert response is not None
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    if isinstance(content, list):
        content = " ".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    text = " ".join(str(content).split())
    if not text:
        raise InterpretationError("The model returned an empty interpretation.")
    return text


def _prompt(wording: str) -> str:
    return (
        "This figure is the body of a principle. Wording: "
        f"{wording}\n"
        "Interpret what it means. Do not describe its layout. "
        "One short paragraph. Do not add a rule it does not state."
    )


def load_api_key() -> str:
    existing = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if existing:
        return existing
    path = Path(__file__).resolve().parents[1] / ".env"
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        if name.strip() == "OPENROUTER_API_KEY":
            return value.strip().strip('"').strip("'")
    return ""
