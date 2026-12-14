"""Fixed destinations. No redirects, tools, automatic retries or cross-provider failover."""

import json
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from typing import Protocol

from pydantic import BaseModel, SecretStr


class ProviderError(ValueError):
    pass


class Provider(Protocol):
    name: str
    model: str

    def generate(self, prompt: str, data: str, output: type[BaseModel]) -> tuple[str, dict]: ...


def post(connection, path, body, headers):
    try:
        connection.request(
            "POST", path, json.dumps(body).encode(), {"Content-Type": "application/json", **headers}
        )
        response = connection.getresponse()
        if response.status != 200:
            raise ProviderError(
                f"Provider returned HTTP {response.status}. Check credentials, model and quota."
            )
        return json.loads(response.read(2_000_000))
    finally:
        connection.close()


class OpenAI:
    name = "openai"

    def __init__(self, model: str, key: SecretStr):
        self.model = model
        self.key = key

    def generate(self, prompt, data, output):
        body = {
            "model": self.model,
            "store": False,
            "instructions": prompt,
            "input": data,
            "max_output_tokens": 8192,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": output.__name__,
                    "strict": True,
                    "schema": output.model_json_schema(),
                }
            },
        }
        reply = post(
            HTTPSConnection("api.openai.com", timeout=120),
            "/v1/responses",
            body,
            {"Authorization": "Bearer " + self.key.get_secret_value()},
        )
        if reply["status"] != "completed":
            raise ProviderError("OpenAI response incomplete")
        parts = [
            part["text"]
            for item in reply["output"]
            if item["type"] == "message"
            for part in item["content"]
            if part["type"] == "output_text"
        ]
        if len(parts) != 1:
            raise ProviderError("No single structured response")
        return parts[0], reply.get("usage", {})


class Ollama:
    name = "ollama"

    def __init__(self, model):
        self.model = model

    def generate(self, prompt, data, output):
        body = {
            "model": self.model,
            "stream": False,
            "format": output.model_json_schema(),
            "options": {"temperature": 0, "num_predict": 8192},
            "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": data}],
        }
        reply = post(HTTPConnection("127.0.0.1", 11434, timeout=300), "/api/chat", body, {})
        if not reply["done"] or reply.get("done_reason") == "length":
            raise ProviderError("Incomplete Ollama response")
        return reply["message"]["content"], {
            "input_tokens": reply.get("prompt_eval_count"),
            "output_tokens": reply.get("eval_count"),
        }


def configured(settings):
    if settings.ai_provider == "ollama":
        if not settings.ollama_model.strip() or "cloud" in settings.ollama_model.lower():
            raise ProviderError("Set CWP_OLLAMA_MODEL to an installed local model")
        return Ollama(settings.ollama_model)
    if not settings.openai_api_key or not settings.openai_api_key.get_secret_value().strip():
        raise ProviderError("Set OPENAI_API_KEY locally before using OpenAI")
    return OpenAI(settings.openai_model, settings.openai_api_key)


def request(provider, prompt, data, output):
    try:
        raw, usage = provider.generate(prompt, data, output)
        return output.model_validate_json(raw, strict=True), usage
    except ProviderError:
        raise
    except (OSError, HTTPException, KeyError, TypeError, ValueError, IndexError) as exc:
        raise ProviderError("Provider unavailable or invalid response. No report changes.") from exc
