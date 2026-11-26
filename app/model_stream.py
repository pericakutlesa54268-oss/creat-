"""Assemble a streamed model turn and optionally continue it with tool results."""

import json

import httpx


class ModelUnavailable(Exception):
    pass


async def upstream_events(response):
    data = []
    frame_size = 0
    try:
        async for line in response.aiter_lines():
            if line.startswith("data:"):
                value = line[5:].lstrip(" ")
                frame_size += len(value)
                if frame_size > 64_000:
                    raise ModelUnavailable()
                data.append(value)
            elif not line and data:
                yield "\n".join(data)
                data.clear()
                frame_size = 0
        if data:
            yield "\n".join(data)
    finally:
        data.clear()


async def _streamed_assistant(client, endpoint, headers, options, messages, on_reasoning=None):
    fragments = {"content": [], "reasoning_content": []}
    sizes = dict.fromkeys(fragments, 0)
    saw_reasoning = False
    calls = {}
    finish_reason = None
    try:
        async with client.stream("POST", endpoint, headers=headers, json={**options, "messages": messages}) as response:
            if not response.is_success:
                try:
                    async for chunk in response.aiter_bytes(chunk_size=4096):
                        response.extensions["error_preview"] = chunk
                        break
                except httpx.HTTPError:
                    pass
            response.raise_for_status()
            if "text/event-stream" not in response.headers.get("content-type", "").lower():
                raise ModelUnavailable("Expected text/event-stream from upstream")
            async for event in upstream_events(response):
                if event == "[DONE]":
                    break
                packet = json.loads(event)
                if not isinstance(packet, dict):
                    raise ModelUnavailable("Invalid upstream SSE packet")
                if packet.get("error"):
                    raise ModelUnavailable("Upstream SSE error: " + json.dumps(packet["error"], ensure_ascii=False)[:4096])
                choices = packet.get("choices") or []
                if not choices:
                    continue
                if not isinstance(choices, list) or len(choices) != 1 or finish_reason is not None:
                    raise ModelUnavailable()
                choice = choices[0]
                delta = choice.get("delta") or {}
                if not isinstance(delta, dict) or delta.get("refusal"):
                    raise ModelUnavailable()
                saw_reasoning |= "reasoning_content" in delta
                for field, parts in fragments.items():
                    value = delta.get(field)
                    if value is not None:
                        if not isinstance(value, str):
                            raise ModelUnavailable()
                        sizes[field] += len(value)
                        if sizes[field] > 262_144:
                            raise ModelUnavailable()
                        parts.append(value)
                        if field == "reasoning_content" and value and on_reasoning is not None:
                            await on_reasoning(value)

                for call in delta.get("tool_calls") or ():
                    index = call.get("index")
                    if type(index) is not int or not 0 <= index < 16:
                        raise ModelUnavailable()
                    entry = calls.setdefault(index, {"function": {"name": "", "arguments": ""}})
                    for field in ("id", "type"):
                        value = call.get(field)
                        if value is not None:
                            if not isinstance(value, str) or not value or len(value) > 256:
                                raise ModelUnavailable()
                            if field in entry and entry[field] != value:
                                raise ModelUnavailable()
                            entry[field] = value
                    if entry.get("type", "function") != "function":
                        raise ModelUnavailable()
                    function = call.get("function") or {}
                    for field in ("name", "arguments"):
                        part = function.get(field)
                        if part is not None:
                            if not isinstance(part, str):
                                raise ModelUnavailable()
                            entry["function"][field] += part
                            if len(entry["function"][field]) > 8192:
                                raise ModelUnavailable()
                finish_reason = choice.get("finish_reason")
                if finish_reason not in (None, "stop", "tool_calls"):
                    raise ModelUnavailable(f"Upstream finish_reason={finish_reason!r}")

        if finish_reason is None or (finish_reason == "tool_calls" and not calls):
            raise ModelUnavailable("Upstream stream ended without a complete response")
        if sorted(calls) != list(range(len(calls))):
            raise ModelUnavailable()
        assistant = {"role": "assistant", "content": "".join(fragments["content"]) or None}
        if saw_reasoning:
            parts = fragments["reasoning_content"]
            assistant["reasoning_content"] = "".join(parts) if parts else None
        if calls:
            assistant["tool_calls"] = [calls[index] for index in sorted(calls)]
        return assistant
    finally:
        for parts in fragments.values():
            parts.clear()
        calls.clear()


async def streamed_tool_turn(
    client, endpoint, headers, options, *, system, text, read_result, execute_tool=None, on_reasoning=None,
):
    """Run a self-contained turn. Only explicit tool continuation makes a second request."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]
    assistants = []
    tool_messages = []
    pending = []
    try:
        assistant = await _streamed_assistant(client, endpoint, headers, options, messages, on_reasoning)
        assistants.append(assistant)
        calls = assistant.get("tool_calls", [])
        if execute_tool is not None and calls:
            available = {tool["function"]["name"] for tool in options.get("tools", [])}
            used_ids = set()
            for call in calls:
                call_id = call.get("id")
                name = call["function"]["name"]
                arguments = json.loads(call["function"]["arguments"])
                if (
                    not call_id or call_id in used_ids or call.get("type") != "function"
                    or name not in available or not isinstance(arguments, dict)
                ):
                    raise ModelUnavailable()
                used_ids.add(call_id)
                pending.append((call_id, name, arguments))
            messages.append(assistant)
            for call_id, name, arguments in pending:
                result = await execute_tool(name, arguments)
                tool_message = {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": result if isinstance(result, str) else json.dumps(result, ensure_ascii=False),
                }
                tool_messages.append(tool_message)
                messages.append(tool_message)
            assistant = await _streamed_assistant(client, endpoint, headers, options, messages, on_reasoning)
            assistants.append(assistant)
            if assistant.get("tool_calls"):
                raise ModelUnavailable()
        return read_result(assistant)
    except (httpx.HTTPError, TypeError, ValueError, KeyError, IndexError, AttributeError) as error:
        raise ModelUnavailable() from error
    finally:
        messages.clear()
        pending.clear()
        for response in assistants:
            response.clear()
        assistants.clear()
        for result_message in tool_messages:
            result_message.clear()
        tool_messages.clear()
