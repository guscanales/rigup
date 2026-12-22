# llama.cpp on one GPU

Flags change often. Confirm with `llama-server --help`, and pin the Docker image to a build tag (`server-cuda-bNNNNN`) once a configuration works. A new model may need a newer build than the one you pinned.

## Starting point for a 24 GB card

```bash
llama-server -m model.gguf --alias my-model \
  --host 127.0.0.1 --port 8000 \
  -c 262144 -ngl 999 \
  --flash-attn on \
  --cache-type-k q8_0 --cache-type-v q8_0 \
  --parallel 1 \
  --jinja
```

`--jinja` applies the model's own chat template, which tool calls depend on.

## When it doesn't fit

Read which allocation failed, then take the first step that applies:

1. **KV buffer failed:** use `q4_0` for both cache types, or lower `-c`. Lossier KV can hurt recall and quality, so rerun the long prompt test.
2. **Compute buffer failed:** lower the batch sizes, for example `-b 512 -ub 128`, then `-b 256 -ub 64`. Prefill gets slower.
3. **Vision projector takes the last GB:** add `--no-mmproj-offload` to run it on the CPU. Measured: about 6 seconds for a 1280x800 screenshot, with no extra VRAM.
4. **MoE model bigger than VRAM:** `--fit on` keeps what fits and leaves the rest in system RAM.
5. **Large per-layer embedding tables:** some models can keep these in RAM with `-ot <tensor name>=CPU` at little cost.

Example, measured with a 35B-A3B hybrid model and a 20.5 GB GPU file on a 3090:

| Context | KV | Batch | Result |
|---|---|---|---|
| 262,144 | q8_0 | default | Runs, about 590 MiB free |
| 524,288 | q8_0 | default | Fails on the KV buffer (5,440 MiB) |
| 524,288 | q4_0 | default | Fails on the compute buffer (2,072 MiB) |
| 524,288 | q4_0 | `-b 512 -ub 128` | Runs, 64 MiB free after a 400K token prompt |
| 524,288 | q4_0 | `-b 256 -ub 64` | Runs, 278 MiB free after a 400K token prompt |

A margin this thin only suits a card that does nothing else. With a desktop on the same card, stop earlier.

## Several users at once

- With `--parallel 1`, requests queue and each new user evicts the last one's prompt cache.
- `--parallel 3 --kv-unified` shares one KV pool, so a single request can still use the full context. State `--kv-unified` explicitly: otherwise the pool may be split into fixed shares.
- Each slot adds compute buffer, so check that it still starts.
- When the shared pool fills, running requests can fail with `Context size has been exceeded` (HTTP 500) instead of waiting. Cached prompts count towards it.
- While one user's long prompt is processed, the others slow down sharply.

## Speculative decoding

If the model ships an MTP or draft GGUF, try it:

```bash
--spec-draft-model mtp.gguf --spec-type draft-mtp --spec-draft-n-max 3 -ngld 999
```

It takes VRAM, so compare the speed gain with the context you lose. Check the acceptance rate in the log.

## Thinking models

- Accepted `reasoning_effort` values differ by template. Some reject `none` or `medium` with a 400 or 500. Read the chat template before blaming the server.
- A high default can make short answers slow. Set a low effort on the server for agent work.

## What long context costs

Measured with Qwen3.8-27B at 3-bit, q4 KV and MTP on a 3090. VRAM stayed flat, and the hidden code was found every time.

| Prompt | Prefill | Time to first token | Decode |
|---|---|---|---|
| 82K | 1,029 tok/s | 79 s | 56 tok/s |
| 163K | 757 tok/s | 216 s | 44 tok/s |
| 250K | 595 tok/s | 420 s | 33 tok/s |

The prompt cache makes follow-up turns cheap, but the first long turn takes minutes. Tell the user this before recommending a huge context.
