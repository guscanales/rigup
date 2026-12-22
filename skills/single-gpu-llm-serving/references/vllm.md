# vLLM on one GPU

Flags checked on vLLM 0.26.0 unless noted. Confirm against `vllm serve --help` on the installed version.

## Starting point for a 24 GB card

```bash
vllm serve QuantTrio/Qwen3-Coder-30B-A3B-Instruct-AWQ \
  --host 127.0.0.1 --port 8000 \
  --served-model-name qwen3-coder-30b \
  --quantization awq \
  --max-model-len 81920 \
  --gpu-memory-utilization 0.96 \
  --kv-cache-dtype fp8 \
  --enable-auto-tool-choice --tool-call-parser qwen3_coder
```

## Tuning context

1. Read the startup log. vLLM prints the KV cache size in tokens and how much memory it is leaving unused.
2. **Raise `--gpu-memory-utilization` first.** Measured on this model: going from 0.90 to 0.96 with fp8 KV grew the KV cache from 2.75 to 4.16 GiB and usable context from 49,152 to 81,920.
3. **`--kv-cache-dtype fp8`** halves KV per token against fp16, with a small quality cost. This is separate from FP8 weights, and it works on a 3090.
4. `--max-model-len` must fit in the KV cache at least once. Leave a margin.
5. Leave about 1 GB of VRAM for activation spikes. If the desktop uses the same card, leave more.

### When to set the KV cache size by hand

Normally let `--gpu-memory-utilization` size it. A fixed value goes stale when the model, KV type or context changes, and a stale value causes crash loops.

The exception: the server passes after a fresh start, then runs out of memory on the first long prompt after a restart. Cached kernels can make a warm start profile less activation memory and give too much to KV. Fix the size with `--kv-cache-memory-bytes`, using `kv_budget.py` for the value plus about 10%. Recalculate it whenever the model, KV type or context changes. Test one cold start and two warm ones, each with a long prompt.

## Tool calling

Clients that send `tool_choice: auto` need both `--enable-auto-tool-choice` and a matching `--tool-call-parser`.

| Model family | Parser that passed 6/6 |
|---|---|
| Qwen3-Coder-30B, Qwen3.6 REAP | `qwen3_coder` |
| Qwen3.8-27B INT4 | `qwen3_xml` |

Some models can't be fixed with a parser. Qwen2.5-Coder-14B-AWQ kept writing `<tools>` where its own template asks for `<tool_call>`, at temperature 0, so nothing parsed. Choose a model that passes, even if it leaves less headroom.

## Hybrid attention models

These errors tend to appear one after another:

| Error is about | Fix |
|---|---|
| Prefix caching and the Mamba block size | `--max-num-batched-tokens` at or above the block size it names (2096 in this case, so 4096, or 2560 to save memory) |
| Not enough Mamba cache blocks | Lower `--max-num-seqs` from the default 256 to 8, or 1 on a very tight fit |
| NaN output | `--dtype bfloat16` |

## Measured on an RTX 3090

| Model | Context | Speed | Notes |
|---|---|---|---|
| Qwen3-Coder-30B-A3B AWQ | 81,920 | 185 tok/s | Text only |
| Qwen3.6-VL-REAP-26B-A3B W4A16 | 262,144 | 165 tok/s | Vision on, fp8 KV, `--max-num-seqs 8` |
| Qwen3.8-27B INT4 with MTP | 38,912 | 70 tok/s | Dense; too little context for most coding agents |

## Things that did not pay off

- **Sleep mode** (`--enable-sleep-mode`) to share the card. Its allocator reserved about 4 GB on top of the weights and ran out of memory at every useful context. Stopping and starting took about 90 seconds and kept the full context.
- **Reserving a slice for ComfyUI.** Giving up 5 GB cut an 81,920 token context to about 12,000, and 5 GB still wasn't enough for a Flux model.

## vLLM-Omni for speech

Measured moving a Qwen3-TTS 1.7B service from a synchronous Transformers server to vLLM-Omni, with chunks of up to 4,500 characters. RTF is generation time divided by audio length, so below 1.0 is faster than playback.

| Requests at once | Old RTF | Old p50 | New RTF | New p50 |
|---|---|---|---|---|
| 1 | 0.47 | 165 s | 0.25 | 62 s |
| 8 | 1.94 | 751 s | 0.50 | 128 s |
| 16 | 3.95 | 1,507 s | 0.71 | 137 s |

- **`--gpu-memory-utilization` applied per pipeline stage.** Two stages at 0.45 tried to claim about 0.9 of the card. Tune by watching `nvidia-smi`.
- `beginAllocateToPool: already recording to mempool_id` at startup: the stages collided while capturing CUDA graphs. `--enforce-eager` fixed it, at some cost in speed.
- `No such file or directory: 'ninja'` under systemd: the service didn't see the virtualenv's `bin`. Install the system package (`ninja-build`) or set `PATH` in the unit.
- Measure RTF and p95 at the real number of parallel requests. A single request hides queueing.
