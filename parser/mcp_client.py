import json
import logging
import time

import requests

logger = logging.getLogger(__name__)

MCP_URL = "https://mcp001.vkusvill.ru/mcp"
HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}
MAX_RETRIES = 3
RETRY_DELAY = 5
MCP_PROTOCOL_VERSION = "2025-03-26"


class VkusvillMCP:
    def __init__(self, url: str = MCP_URL):
        self.url = url
        self._id = 0
        self.session_id = None
        self._initialized = False
        self._supports_handshake = True

    def _send(self, payload: dict, *, expect_response: bool = True) -> dict:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                headers = dict(HEADERS)
                if self.session_id:
                    headers["MCP-Session-Id"] = self.session_id
                if self._initialized:
                    headers["MCP-Protocol-Version"] = MCP_PROTOCOL_VERSION

                response = requests.post(
                    self.url,
                    json=payload,
                    headers=headers,
                    timeout=30,
                )
                response.raise_for_status()
                self.session_id = response.headers.get(
                    "MCP-Session-Id", self.session_id
                )
                if not expect_response or not response.content:
                    return {}
                return response.json()
            except requests.exceptions.RequestException as e:
                method = payload.get("method", "unknown")
                logger.warning(
                    "Попытка %d/%d для %s не удалась: %s",
                    attempt, MAX_RETRIES, method, e,
                )
                if attempt < MAX_RETRIES:
                    time.sleep(RETRY_DELAY * attempt)
                else:
                    raise

    def _try_initialize(self) -> None:
        if self._initialized or not self._supports_handshake:
            return

        self._id += 1
        try:
            response = self._send({
                "jsonrpc": "2.0",
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {
                        "name": "Telegramm-Sport-Bot",
                        "version": "1.0.0",
                    },
                },
                "id": self._id,
            })
        except Exception:
            self._supports_handshake = False
            return

        if response.get("error"):
            self._supports_handshake = False
            return

        negotiated = (response.get("result") or {}).get("protocolVersion")
        if negotiated:
            self._initialized = True
            try:
                self._send({
                    "jsonrpc": "2.0",
                    "method": "notifications/initialized",
                    "params": {},
                }, expect_response=False)
            except Exception:
                pass

    def _call(self, method: str, params: dict) -> dict:
        self._try_initialize()
        self._id += 1
        response = self._send({
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": self._id,
        })
        if response.get("error"):
            raise RuntimeError(f"MCP {method} failed: {response['error']}")
        return response

    def _extract_text_payload(self, response: dict) -> dict:
        result = response.get("result") or {}
        content = result.get("content") or []
        if content and isinstance(content, list):
            text = content[0].get("text")
            if text:
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    pass
        return response

    def list_tools(self) -> list[dict]:
        result = self._call("tools/list", {})
        return result.get("result", {}).get("tools", [])

    def search_products(self, query: str, page: int = 1, mode: str = "full") -> dict:
        response = self._call("tools/call", {
            "name": "vkusvill_products_search",
            "arguments": {"q": query, "page": page, "mode": mode},
        })
        return self._extract_text_payload(response)

    def product_details(self, product_id: str) -> dict:
        response = self._call("tools/call", {
            "name": "vkusvill_product_details",
            "arguments": {"id": product_id},
        })
        return self._extract_text_payload(response)
