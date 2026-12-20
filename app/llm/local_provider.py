import requests

from app.llm.base import LLMProvider


class LocalProvider(LLMProvider):

    def __init__(
        self,
        server_url="http://127.0.0.1:8080",
        model="Qwen2.5-Coder-1.5B"
    ):
        self.server_url = server_url.rstrip("/")
        self.model = model

    def generate(self, prompt: str) -> str:

        url = f"{self.server_url}/completion"

        payload = {
            "prompt": prompt,
            "n_predict": 120,
            "temperature": 0.1,
            "stream": False,
        }

        try:
            response = requests.post(
                url,
                json=payload,
                timeout=180
            )

        except requests.Timeout:
            raise RuntimeError(
                "Local LLM server timed out."
            )

        except requests.RequestException as exc:
            raise RuntimeError(
                "Could not connect to llama-server."
            ) from exc

        if response.status_code != 200:
            raise RuntimeError(
                f"llama-server returned HTTP "
                f"{response.status_code}."
            )

        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get("content"), str):
            raise RuntimeError("llama-server returned an invalid completion.")
        return data["content"].strip()
