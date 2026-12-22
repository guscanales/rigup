---
name: single-gpu-llm-serving
description: Fit, tune and operate self-hosted LLMs on one consumer NVIDIA GPU (12 to 24 GB) with vLLM or llama.cpp. Use when a model runs out of memory or won't start, when choosing a quant, context length or KV cache type for a card, when a local model's tool calls come back empty in Claude Code or OpenCode, when pointing a coding agent at a local server, or when an LLM, ComfyUI and a TTS server have to share the same card.
license: MIT
---

# Single GPU LLM serving

On one gaming card, almost every problem is a VRAM budget problem. Work out the budget before changing flags, change one thing at a time, and test the result with real tool calls and a long prompt.

Numbers marked "measured" come from one RTX 3090 (24 GB). Treat them as a starting point on other cards.

## 1. Look before you touch anything

```bash
nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,driver_version --format=csv
nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv
```

If another process holds VRAM, find out what it is and ask before stopping it. It may be someone's training run. A server that loads its model on first request shows 0 GB while idle, so also check which GPU services are running, not only what `nvidia-smi` lists.

## 2. Do the budget

```
VRAM = weights + KV cache + compute buffers + ~0.5 to 1 GB slack
KV bytes per token = full-attention layers x 2 x KV heads x head_dim x bytes per value
```

Bytes per value: 2 for fp16/bf16, 1 for fp8 or q8, about 0.5 for q4.

Run the calculator on the model's `config.json`:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/kv_budget.py" --config config.json --kv-gb 4.16 --dtype fp8
python3 "${CLAUDE_SKILL_DIR}/scripts/kv_budget.py" --layers 48 --kv-heads 4 --head-dim 128 --context 81920 --dtype fp8
```

What this tells you:

- **A smaller weight quant does not shrink the KV cache per token.** It only frees room for more of it. KV per token is fixed by the architecture and the KV type.
- **Hybrid attention models fit far more context.** When only some layers use full attention, only those hold a growing KV cache. A 40 layer model with 10 full-attention layers and 2 KV heads costs about 10 KiB per token at fp8. A 48 layer model with full attention everywhere and 4 KV heads costs 48 KiB.
- **Check the real download size, not the "Int4" label.** Some Int4 repos leave embeddings, `lm_head` and the vision tower at bf16, which can add several GB.

## 3. Pick the engine

| Situation | Engine |
|---|---|
| Several requests at once, and the weights leave room for KV | vLLM |
| Dense model that barely fits, or you need the longest context | llama.cpp with a GGUF: it quantizes embeddings and `lm_head` too, and offers q4 KV |
| 12 or 16 GB card, MoE model bigger than VRAM | llama.cpp with `--fit on`, spilling to system RAM |
| Apple Silicon | llama.cpp with Metal |

Avoid GGUF on vLLM for MoE models. Support is experimental and you lose the fast AWQ kernels.

Read [references/vllm.md](references/vllm.md) or [references/llamacpp.md](references/llamacpp.md) for flags, known startup errors and measured configurations.

## 4. Verify, in this order

A model that loads is not a model that works. Do not report success until all of these pass:

1. **Short request** returns text.
2. **Tool calls** parse on every API the client uses:
   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/toolcheck.py" --base-url http://localhost:8000
   ```
   It sends three requests each to the OpenAI and Anthropic endpoints at temperature 0. Anything below 6/6 rules the model out for coding agents.
3. **Long prompt** near the context limit, with a random code hidden in the middle for the model to retrieve. This catches memory that is only allocated during prefill.
4. **Restart the server and repeat 1 and 3.** Warm starts can profile memory differently from a cold start.
5. Record VRAM used and free after the long prompt, not after startup.

One retrieved code proves the context loads. It does not prove coding quality at that length, so don't claim that.

## 5. Connect a coding agent

vLLM and llama.cpp both serve `/v1/messages`, so Claude Code connects without a proxy:

```bash
export ANTHROPIC_BASE_URL=http://localhost:8000
export ANTHROPIC_AUTH_TOKEN=your-server-key   # any text if the server has no key
export ANTHROPIC_MODEL=your-served-model-name
claude
```

Set these for one shell instead of in global settings, so plain `claude` keeps using the normal account. Agent system prompts and tool definitions can take about 25K tokens, so a 32K context leaves little room to work. Expect weaker results than Claude models.

## 6. Share the card

Two big models rarely fit at once, and splitting the card usually ruins both. Prefer named modes where one service owns the GPU, with a VRAM check before each start. Read [references/gpu-sharing.md](references/gpu-sharing.md) before adding a second GPU service, ComfyUI or a TTS server.

[RigUp](https://github.com/guscanales/rigup) is a ready-made version of this: an installer and dashboard with tested recipes.

## 7. Don't expose the port by accident

- vLLM and llama.cpp have no authentication by default. Pass `--api-key`, or bind to localhost.
- **Docker published ports bypass `ufw`.** `-p 8000:8000` can be reachable from the network even when `ufw status` says the port is closed. Use `-p 127.0.0.1:8000:8000`, or filter in the `DOCKER-USER` chain.
- For remote access use a VPN or an authenticated reverse proxy, not a router port forward. Then test from outside the network.

## Quick diagnosis

| Symptom | Likely cause | First move |
|---|---|---|
| `Free memory on device ... is less than desired GPU memory utilization` | Another process holds VRAM | List compute apps (section 1) |
| Container restarts over and over | Impossible config plus an automatic restart policy | Set `restart: "no"`, then read the first error, not the last |
| Loads, then dies on the first long prompt | No slack for prefill buffers | Lower the batch size, or cap the KV cache |
| `tool_calls` is `null` but the text contains tags | Wrong parser, or the model emits the wrong format | Try the documented parser, then change model |
| `No available memory for the cache blocks` | Weights use the whole allowance | Raise utilization, or use smaller weights |
| `nvidia-smi` fails after an update | New kernel without a matching NVIDIA module | See the driver section in gpu-sharing.md |
| Output is NaN or garbage at fp16 | Architecture needs bf16 | `--dtype bfloat16` |
