#!/usr/bin/env python3
"""Check that a local LLM server returns parsed tool calls.

Sends the same request to the OpenAI and Anthropic endpoints at temperature 0
and checks the tool name and arguments. Exit code 0 only if every call passes.

  toolcheck.py --base-url http://localhost:8000 [--model NAME] [--runs 3]

If the server needs a key, put it in the LLM_API_KEY environment variable.
It talks only to --base-url. No dependencies.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

PROMPT = "Use the tool to add 1734 and 2918. Do not calculate it yourself."
EXPECTED = {"a": 1734, "b": 2918}
SCHEMA = {
    "type": "object",
    "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
    "required": ["a", "b"],
}
DESCRIPTION = "Add two integers and return the sum."


def call(base, path, body, timeout):
    headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
    key = os.environ.get("LLM_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
        headers["x-api-key"] = key
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def openai_call(base, model, timeout):
    reply = call(base, "/v1/chat/completions", {
        "model": model, "temperature": 0, "max_tokens": 2048, "tool_choice": "auto",
        "messages": [{"role": "user", "content": PROMPT}],
        "tools": [{"type": "function", "function": {
            "name": "add_numbers", "description": DESCRIPTION, "parameters": SCHEMA}}],
    }, timeout)
    message = reply["choices"][0]["message"]
    calls = message.get("tool_calls") or []
    if not calls:
        return None, None, message.get("content")
    function = calls[0]["function"]
    return function["name"], json.loads(function["arguments"]), None


def anthropic_call(base, model, timeout):
    reply = call(base, "/v1/messages", {
        "model": model, "temperature": 0, "max_tokens": 2048,
        "messages": [{"role": "user", "content": PROMPT}],
        "tools": [{"name": "add_numbers", "description": DESCRIPTION, "input_schema": SCHEMA}],
    }, timeout)
    for block in reply["content"]:
        if block.get("type") == "tool_use":
            return block["name"], block["input"], None
    return None, None, "".join(block.get("text", "") for block in reply["content"])


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--model", help="default: the first model the server lists")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    base = args.base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]

    try:
        model = args.model or call(base, "/v1/models", None, args.timeout)["data"][0]["id"]
    except (OSError, ValueError, KeyError, IndexError) as error:
        sys.exit(f"Could not read {base}/v1/models: {error}")
    print(f"Model: {model}")

    passed = 0
    for label, send in (("OpenAI", openai_call), ("Anthropic", anthropic_call)):
        for number in range(1, args.runs + 1):
            try:
                name, arguments, text = send(base, model, args.timeout)
                if name == "add_numbers" and arguments == EXPECTED:
                    passed += 1
                    result = "ok"
                elif name is None:
                    result = f"FAIL, no parsed tool call. Text: {(text or '')[:200]!r}"
                else:
                    result = f"FAIL, got {name}({arguments})"
            except urllib.error.HTTPError as error:
                result = f"FAIL, HTTP {error.code}: {error.read()[:200].decode(errors='replace')}"
            except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
                result = f"FAIL, {type(error).__name__}: {error}"
            print(f"{label:<9} {number}: {result}")

    total = args.runs * 2
    print(f"{passed}/{total} passed")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
