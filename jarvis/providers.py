from __future__ import annotations

import json
import urllib.error
import urllib.request


class ProviderError(RuntimeError):
    pass


class ModelProvider:
    def __init__(self, config: dict):
        self.config = config
        self.provider = str(config.get("provider", "ollama")).lower()
        self.base_url = str(config.get("base_url", "")).rstrip("/")
        self.api_key = str(config.get("api_key", ""))
        self.timeout = int(config.get("request_timeout", 120))
        self.model = str(config.get("model", ""))

    def _request(self, url: str, payload: dict | None = None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1200]
            raise ProviderError(f"HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ProviderError(f"Не удалось обратиться к API: {exc}") from exc

    def list_models(self) -> list[str]:
        if self.provider == "ollama":
            base = self.base_url.removesuffix("/v1")
            result = self._request(base + "/api/tags")
            return sorted(item.get("name", "") for item in result.get("models", []) if item.get("name"))
        result = self._request(self.base_url + "/models")
        return sorted(item.get("id", "") for item in result.get("data", []) if item.get("id"))

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        if not self.model:
            raise ProviderError("Сначала выбери модель в Settings.")
        if self.provider == "ollama":
            base = self.base_url.removesuffix("/v1")
            payload = {"model": self.model, "messages": messages, "tools": tools, "stream": False}
            result = self._request(base + "/api/chat", payload)
            message = result.get("message")
        else:
            payload = {"model": self.model, "messages": messages, "tools": tools, "tool_choice": "auto", "stream": False}
            result = self._request(self.base_url + "/chat/completions", payload)
            choices = result.get("choices", [])
            message = choices[0].get("message") if choices else None
        if not isinstance(message, dict):
            raise ProviderError("API вернул ответ в неизвестном формате.")
        return message
