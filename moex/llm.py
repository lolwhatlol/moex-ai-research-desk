"""Optional structured Responses API client for the research committee."""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ModelError(RuntimeError):
    """The model did not return a usable research result."""


def ask(model, instructions, evidence, schema):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise ModelError("OPENAI_API_KEY is missing")
    body = {
        "model": model,
        "instructions": instructions,
        "input": json.dumps(evidence, ensure_ascii=False),
        "store": False,
        "max_output_tokens": 1800,
        "text": {"format": {
            "type": "json_schema", "name": "research_review", "strict": True, "schema": schema,
        }},
    }
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=45) as response:
            data = json.load(response)
    except HTTPError as exc:
        raise ModelError(f"OpenAI Responses HTTP {exc.code}") from None
    except (URLError, OSError, ValueError):
        raise ModelError("OpenAI Responses transport or JSON error") from None
    try:
        if data["status"] != "completed":
            raise ValueError
        texts = [
            part["text"]
            for item in data["output"] if item.get("type") == "message"
            for part in item["content"] if part["type"] == "output_text"
        ]
        return json.loads("".join(texts)), data["model"]
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ModelError("OpenAI Responses returned no usable structured output") from None
