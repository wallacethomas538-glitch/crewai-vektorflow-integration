"""Local mock LLM backends that clone the wire formats of three providers.

Purpose: exercise crewAI's REAL provider code paths (native OpenAI-compatible
client, native google-genai client) end-to-end without any paid API key and
without any network egress.

Backends emulated:
  * "opencode" - OpenAI-compatible /v1/chat/completions  (OpenCode clone)
  * "muse"     - OpenAI-compatible /v1/chat/completions  (Meta Muse clone)
  * "gemini"   - Google /v1beta/models/<m>:generateContent (Gemini clone)

Every reply is deterministic: same request -> same reply. Nothing here talks
to the internet; the server binds 127.0.0.1 only.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# --------------------------------------------------------------------------
# schema -> deterministic instance
# --------------------------------------------------------------------------


def _resolve_ref(schema: dict[str, Any], root: dict[str, Any]) -> dict[str, Any]:
    node = schema
    seen = 0
    while isinstance(node, dict) and "$ref" in node and seen < 20:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            return {"type": "string"}
        target: Any = root
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(target, dict) and part in target:
                target = target[part]
            else:
                return {"type": "string"}
        node = target
        seen += 1
    return node if isinstance(node, dict) else {"type": "string"}


def _string_value(schema: dict[str, Any], prop: str) -> str:
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        return str(enum[0])
    fmt = str(schema.get("format", ""))
    if fmt == "email":
        return "mock@vektorflow.test"
    if fmt == "date-time":
        return "2026-01-01T00:00:00Z"
    if fmt == "date":
        return "2026-01-01"
    if fmt == "uri":
        return "https://vektorflow.test/mock"
    if fmt == "uuid":
        return "00000000-0000-4000-8000-000000000000"
    return f"mock-{prop}"


def schema_instance(schema: dict[str, Any], root: dict[str, Any] | None = None,
                    prop: str = "value", depth: int = 0) -> Any:
    """Build one deterministic value that satisfies ``schema``."""
    root = root if root is not None else schema
    if depth > 8:
        return None
    node = _resolve_ref(schema, root)

    if "const" in node:
        return node["const"]
    for key in ("anyOf", "oneOf"):
        options = node.get(key)
        if isinstance(options, list) and options:
            non_null = [o for o in options if o.get("type") != "null"]
            return schema_instance(non_null[0] if non_null else options[0], root, prop, depth + 1)
    if "allOf" in node and isinstance(node["allOf"], list) and node["allOf"]:
        merged: dict[str, Any] = {}
        for part in node["allOf"]:
            part = _resolve_ref(part, root)
            merged.update(part)
        return schema_instance(merged, root, prop, depth + 1)

    kind = node.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "string")

    if kind == "object" or "properties" in node:
        props = node.get("properties") or {}
        return {
            name: schema_instance(sub, root, name, depth + 1)
            for name, sub in props.items()
        }
    if kind == "array":
        items = node.get("items") or {"type": "string"}
        count = max(1, int(node.get("minItems") or 1))
        return [schema_instance(items, root, prop, depth + 1) for _ in range(min(count, 2))]
    if kind == "integer":
        return int(node.get("minimum") or 1)
    if kind == "number":
        return float(node.get("minimum") or 1.0)
    if kind == "boolean":
        return True
    if kind == "null":
        return None
    return _string_value(node, prop)


# --------------------------------------------------------------------------
# request inspection helpers
# --------------------------------------------------------------------------


def _first_user_text(messages: list[dict[str, Any]]) -> str:
    for msg in messages:
        if msg.get("role") == "user":
            return _content_text(msg.get("content"))
    return _content_text(messages[-1].get("content")) if messages else ""


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, dict):
                out.append(str(part.get("text", "")))
            elif isinstance(part, str):
                out.append(part)
        return " ".join(out)
    return "" if content is None else str(content)


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:8]


def _openai_tool_names(tools: Any) -> list[tuple[str, dict[str, Any]]]:
    found: list[tuple[str, dict[str, Any]]] = []
    if not isinstance(tools, list):
        return found
    for tool in tools:
        fn = tool.get("function") if isinstance(tool, dict) else None
        if isinstance(fn, dict) and fn.get("name"):
            found.append((fn["name"], fn.get("parameters") or {}))
    return found


def _gemini_tool_names(tools: Any) -> list[tuple[str, dict[str, Any]]]:
    found: list[tuple[str, dict[str, Any]]] = []
    if not isinstance(tools, list):
        return found
    for tool in tools:
        decls = tool.get("functionDeclarations") or tool.get("function_declarations") or []
        for decl in decls:
            if decl.get("name"):
                params = decl.get("parameters") or decl.get("parametersJsonSchema") or {}
                found.append((decl["name"], params))
    return found


# --------------------------------------------------------------------------
# deterministic reply planning
# --------------------------------------------------------------------------


def _extract_react_tools(full_text: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse crewAI's prompt-embedded tool descriptions:
    ``Tool Name: X\\nTool Arguments: {...}``."""
    found: list[tuple[str, dict[str, Any]]] = []
    for match in re.finditer(r"Tool Name:\s*([A-Za-z0-9_\-]+)\s*\n\s*Tool Arguments:\s*", full_text):
        name = match.group(1)
        idx = match.end()
        if idx >= len(full_text) or full_text[idx] != "{":
            found.append((name, {}))
            continue
        depth = 0
        end = idx
        for pos in range(idx, len(full_text)):
            if full_text[pos] == "{":
                depth += 1
            elif full_text[pos] == "}":
                depth -= 1
                if depth == 0:
                    end = pos + 1
                    break
        try:
            params = json.loads(full_text[idx:end])
        except json.JSONDecodeError:
            params = {}
        found.append((name, params if isinstance(params, dict) else {}))
    return found


@dataclass
class Plan:
    kind: str                       # "text" | "tool" | "json" | "react"
    text: str = ""
    tool_name: str = ""
    tool_args: dict[str, Any] = field(default_factory=dict)
    json_payload: dict[str, Any] | None = None


def plan_reply(backend: str, prompt: str, tools: list[tuple[str, dict[str, Any]]],
               response_schema: dict[str, Any] | None, had_tool_result: bool,
               tool_result_text: str = "", react_tools: list[tuple[str, dict[str, Any]]] | None = None,
               observation: str | None = None) -> Plan:
    tag = f"[{backend}]"

    if observation is not None:
        return Plan(
            kind="text",
            text=(
                "Thought: the tool already answered, so I can finish.\n"
                f"Final Answer: {tag} tool output observed -> {observation[:300] or 'empty'}"
            ),
        )

    if had_tool_result:
        return Plan(
            kind="text",
            text=(
                "Thought: the tool already answered, so I can finish.\n"
                f"Final Answer: {tag} tool output observed -> {tool_result_text[:300] or 'empty'}"
            ),
        )

    marker = re.search(r"USE_TOOL:([A-Za-z0-9_\-]+)", prompt)
    if react_tools:
        # Prompt-based ReAct (crewAI's Gemini tool path): answer with
        # Thought / Action / Action Input lines.
        wanted = marker.group(1) if marker else None
        chosen = next((t for t in react_tools if t[0] == wanted), react_tools[0])
        name, params = chosen
        args = schema_instance(params, params, "arg") if params else {}
        if not isinstance(args, dict):
            args = {"input": args}
        action_input = json.dumps(args, sort_keys=True)
        return Plan(
            kind="react", tool_name=name, tool_args=args,
            text=(f"Thought: I will use {name} to answer this request.\n"
                  f"Action: {name}\nAction Input: {action_input}"),
        )

    if marker and tools:
        wanted = marker.group(1)
        chosen = next((t for t in tools if t[0] == wanted), tools[0])
        name, params = chosen
        args = schema_instance(params, params, "arg") if params else {}
        if not isinstance(args, dict):
            args = {"input": args}
        return Plan(kind="tool", tool_name=name, tool_args=args)

    if response_schema:
        return Plan(kind="json", json_payload=schema_instance(response_schema, response_schema))

    head = " ".join(prompt.split())[:220]
    return Plan(
        kind="text",
        text=(
            f"Thought: {tag} backend handled this workflow step deterministically.\n"
            f"Final Answer: {tag} {head} ::digest={_digest(prompt)}"
        ),
    )


# --------------------------------------------------------------------------
# HTTP layer
# --------------------------------------------------------------------------


@dataclass
class BackendStats:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    errors: int = 0
    tool_calls: int = 0


class MockState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []
        self.stats: dict[str, BackendStats] = {}
        self.fail_next: dict[str, int] = {}
        self.rate_limit_next: dict[str, int] = {}
        self.retry_after: dict[str, str] = {}
        self.delay_seconds: dict[str, float] = {}

    def note(self, backend: str, path: str, payload: dict[str, Any]) -> None:
        with self.lock:
            self.requests.append({"backend": backend, "path": path, "payload": payload,
                                  "ts": time.time()})
            self.stats.setdefault(backend, BackendStats()).calls += 1

    def stat(self, backend: str) -> BackendStats:
        with self.lock:
            return self.stats.setdefault(backend, BackendStats())

    def reset(self) -> None:
        with self.lock:
            self.requests.clear()
            self.stats.clear()
            self.fail_next.clear()
            self.rate_limit_next.clear()
            self.retry_after.clear()
            self.delay_seconds.clear()


STATE = MockState()

BACKEND_BY_MODEL = {
    "opencode-clone": "opencode",
    "opencode-clone-mini": "opencode",
    "muse-clone": "muse",
    "muse-clone-mini": "muse",
    "gemini-clone": "gemini",
}


def _backend_for(model: str) -> str:
    if model in BACKEND_BY_MODEL:
        return BACKEND_BY_MODEL[model]
    lowered = model.lower()
    for key, value in BACKEND_BY_MODEL.items():
        if key in lowered:
            return value
    return "opencode"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: Any) -> None:  # keep pytest output clean
        return

    # -- plumbing ---------------------------------------------------------
    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return {}

    def _send_json(
        self,
        payload: dict[str, Any],
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_rate_limit(self, backend: str) -> None:
        """Send a deterministic HTTP 429 (with Retry-After) for tests."""
        headers = {}
        retry_after = STATE.retry_after.get(backend)
        if retry_after is not None:
            headers["Retry-After"] = retry_after
        self._send_json(
            {"error": {
                "message": "mock rate limit exceeded",
                "type": "rate_limit_error",
                "param": None,
                "code": "rate_limit_exceeded",
            }},
            429,
            headers=headers,
        )

    def _send_sse(self, chunks: list[str]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(f"data: {chunk}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True

    # -- routing ----------------------------------------------------------
    def do_GET(self) -> None:
        if self.path.rstrip("/") in ("/health", "/v1/health"):
            self._send_json({"status": "ok", "backends": sorted(BACKEND_BY_MODEL)})
            return
        if self.path.startswith("/v1/models"):
            self._send_json({"object": "list", "data": [
                {"id": name, "object": "model", "owned_by": "mock"}
                for name in BACKEND_BY_MODEL
            ]})
            return
        self._send_json({"error": {"message": "not found"}}, 404)

    def do_POST(self) -> None:
        path = self.path.split("?")[0]
        body = self._read_json()
        if path.endswith("/chat/completions"):
            self._handle_openai(body)
        elif re.search(r"/models/[^:]+:(generateContent|streamGenerateContent)$", path):
            model = re.search(r"/models/([^:]+):", path).group(1)  # type: ignore[union-attr]
            streaming = path.endswith("streamGenerateContent")
            self._handle_gemini(model, body, streaming)
        elif path.endswith("/embeddings"):
            self._handle_embeddings(body)
        else:
            self._send_json({"error": {"message": f"unhandled path {path}"}}, 404)

    # -- openai-compatible ------------------------------------------------
    def _handle_openai(self, body: dict[str, Any]) -> None:
        model = str(body.get("model") or "opencode-clone")
        backend = _backend_for(model)
        STATE.note(backend, "chat.completions", body)

        stats = STATE.stat(backend)
        with STATE.lock:
            remaining_limit = STATE.rate_limit_next.get(backend, 0)
            if remaining_limit:
                STATE.rate_limit_next[backend] = remaining_limit - 1
        if remaining_limit:
            with STATE.lock:
                stats.errors += 1
            self._send_rate_limit(backend)
            return
        with STATE.lock:
            remaining_fail = STATE.fail_next.get(backend, 0)
            if remaining_fail:
                STATE.fail_next[backend] = remaining_fail - 1
        if remaining_fail:
            with STATE.lock:
                stats.errors += 1
            self._send_json({"error": {"message": "mock injected failure",
                                       "type": "server_error"}}, 500)
            return
        delay = STATE.delay_seconds.get(backend, 0.0)
        if delay:
            time.sleep(delay)

        messages = body.get("messages") or []
        prompt = _first_user_text(messages)
        had_tool_result = any(m.get("role") == "tool" for m in messages)
        tool_result_text = ""
        for msg in messages:
            if msg.get("role") == "tool":
                tool_result_text = _content_text(msg.get("content"))
        tools = _openai_tool_names(body.get("tools"))

        schema = None
        rf = body.get("response_format")
        if isinstance(rf, dict):
            if rf.get("type") == "json_schema":
                schema = (rf.get("json_schema") or {}).get("schema")
            elif rf.get("type") == "json_object":
                schema = {"type": "object", "properties": {"result": {"type": "string"}}}

        plan = plan_reply(backend, prompt, tools, schema, had_tool_result, tool_result_text)
        prompt_tokens = max(1, len(prompt) // 4)
        completion_tokens = max(1, len(plan.text) // 4)

        if plan.kind == "tool":
            with STATE.lock:
                stats.tool_calls += 1
            payload = {
                "id": f"chatcmpl-mock-{stats.calls}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "choices": [{
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": f"call_mock_{stats.calls}",
                            "type": "function",
                            "function": {"name": plan.tool_name,
                                         "arguments": json.dumps(plan.tool_args)},
                        }],
                    },
                    "finish_reason": "tool_calls",
                }],
                "usage": {"prompt_tokens": prompt_tokens,
                          "completion_tokens": 12,
                          "total_tokens": prompt_tokens + 12},
            }
        else:
            content = json.dumps(plan.json_payload) if plan.kind == "json" else plan.text
            payload = {
                "id": f"chatcmpl-mock-{stats.calls}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": prompt_tokens,
                          "completion_tokens": completion_tokens,
                          "total_tokens": prompt_tokens + completion_tokens},
            }
        with STATE.lock:
            stats.prompt_tokens += prompt_tokens
            stats.completion_tokens += completion_tokens

        if body.get("stream"):
            text = payload["choices"][0]["message"].get("content") or ""
            chunks = []
            for i in range(0, max(len(text), 1), 40):
                piece = text[i:i + 40]
                chunks.append(json.dumps({
                    "id": payload["id"], "object": "chat.completion.chunk",
                    "created": payload["created"], "model": model,
                    "choices": [{"index": 0, "delta": {"content": piece},
                                 "finish_reason": None}],
                }))
            chunks.append(json.dumps({
                "id": payload["id"], "object": "chat.completion.chunk",
                "created": payload["created"], "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            }))
            self._send_sse(chunks)
            return
        self._send_json(payload)

    # -- gemini -----------------------------------------------------------
    def _handle_gemini(self, model: str, body: dict[str, Any], streaming: bool) -> None:
        backend = "gemini"
        STATE.note(backend, "generateContent", {"model": model, **body})
        stats = STATE.stat(backend)
        with STATE.lock:
            remaining_limit = STATE.rate_limit_next.get(backend, 0)
            if remaining_limit:
                STATE.rate_limit_next[backend] = remaining_limit - 1
        if remaining_limit:
            with STATE.lock:
                stats.errors += 1
            self._send_rate_limit(backend)
            return

        contents = body.get("contents") or []
        texts: list[str] = []
        had_function_response = False
        function_response_text = ""
        for item in contents:
            for part in item.get("parts") or []:
                if "text" in part:
                    texts.append(str(part["text"]))
                if "functionResponse" in part or "function_response" in part:
                    had_function_response = True
                    fr = part.get("functionResponse") or part.get("function_response") or {}
                    function_response_text = json.dumps(fr.get("response", {}))
        prompt = " ".join(texts) or function_response_text

        sys_text = ""
        si = body.get("systemInstruction") or body.get("system_instruction") or {}
        for part in si.get("parts") or []:
            if isinstance(part, dict) and "text" in part:
                sys_text += str(part["text"])
        full_text = sys_text + "\n" + prompt

        tools = _gemini_tool_names(body.get("tools"))
        react_tools = _extract_react_tools(full_text) if not tools else []
        observation = None
        if not had_function_response and "Observation:" in prompt:
            after = prompt.split("Observation:", 1)[1].strip()
            if not after.lower().startswith("the result of the action"):
                observation = after
        gen_cfg = body.get("generationConfig") or body.get("generation_config") or {}
        schema = gen_cfg.get("responseSchema") or gen_cfg.get("response_schema")
        if isinstance(schema, str):
            schema = None

        plan = plan_reply(backend, prompt, tools, schema if isinstance(schema, dict) else None,
                          had_function_response, function_response_text,
                          react_tools=react_tools, observation=observation)

        if plan.kind == "tool":
            with STATE.lock:
                stats.tool_calls += 1
            part: dict[str, Any] = {"functionCall": {"name": plan.tool_name,
                                                    "args": plan.tool_args}}
            finish = "STOP"
        else:
            text = json.dumps(plan.json_payload) if plan.kind == "json" else plan.text
            part = {"text": text}
            finish = "STOP"

        payload = {
            "candidates": [{
                "content": {"parts": [part], "role": "model"},
                "finishReason": finish,
                "index": 0,
            }],
            "usageMetadata": {
                "promptTokenCount": max(1, len(prompt) // 4),
                "candidatesTokenCount": 16,
                "totalTokenCount": max(1, len(prompt) // 4) + 16,
            },
            "modelVersion": model,
        }
        with STATE.lock:
            stats.prompt_tokens += payload["usageMetadata"]["promptTokenCount"]
            stats.completion_tokens += 16

        if streaming:
            self._send_sse([json.dumps(payload)])
            return
        self._send_json(payload)

    # -- embeddings (memory / rag paths) ----------------------------------
    def _handle_embeddings(self, body: dict[str, Any]) -> None:
        inputs = body.get("input")
        if isinstance(inputs, str):
            inputs = [inputs]
        inputs = inputs or [""]
        self._send_json({
            "object": "list",
            "model": body.get("model", "mock-embed"),
            "data": [
                {"object": "embedding", "index": i,
                 "embedding": [float((i + j) % 7) / 7.0 for j in range(16)]}
                for i, _ in enumerate(inputs)
            ],
            "usage": {"prompt_tokens": 1, "total_tokens": 1},
        })


def start(port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    return server, base


if __name__ == "__main__":
    srv, url = start(0)
    print(url, flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.shutdown()
