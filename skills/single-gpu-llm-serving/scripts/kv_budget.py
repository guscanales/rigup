#!/usr/bin/env python3
"""KV cache calculator: bytes per token, context that fits, VRAM a context needs.

Examples:
  kv_budget.py --config config.json --kv-gb 4.16 --dtype fp8
  kv_budget.py --layers 48 --kv-heads 4 --head-dim 128 --context 81920

Reads a local Hugging Face config.json. No network, no dependencies.
Covers standard and hybrid attention. It does not model latent attention (MLA)
and ignores the small fixed state of linear attention layers.
"""

import argparse
import json
import sys

# q8_0 and q4_0 store a 2-byte scale per block of 32 values.
BYTES = {"fp16": 2.0, "bf16": 2.0, "fp8": 1.0, "q8_0": 34 / 32, "q4_0": 18 / 32}
GIB = 1024 ** 3


def from_config(path):
    with open(path, encoding="utf-8") as handle:
        cfg = json.load(handle)
    cfg = cfg.get("text_config") or cfg
    if cfg.get("kv_lora_rank"):
        sys.exit("This model uses latent attention (MLA); this formula does not apply.")
    layers = cfg.get("num_hidden_layers")
    kinds = cfg.get("layer_types")
    sliding = 0
    if kinds:
        layers = sum(kind in ("full_attention", "attention") for kind in kinds)
        sliding = sum(kind == "sliding_attention" for kind in kinds)
    heads = cfg.get("num_attention_heads")
    head_dim = cfg.get("head_dim")
    if not head_dim and heads and cfg.get("hidden_size"):
        head_dim = cfg["hidden_size"] // heads
    return {
        "layers": layers,
        "kv_heads": cfg.get("num_key_value_heads") or heads,
        "head_dim": head_dim,
        "sliding": sliding,
        "window": cfg.get("sliding_window") or 0,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", help="path to the model's config.json")
    parser.add_argument("--layers", type=int, help="layers with full attention")
    parser.add_argument("--kv-heads", type=int)
    parser.add_argument("--head-dim", type=int)
    parser.add_argument("--dtype", choices=BYTES, default="fp8", help="KV cache type")
    parser.add_argument("--kv-gb", type=float, help="GiB available for the KV cache")
    parser.add_argument("--context", type=int, help="context length in tokens")
    args = parser.parse_args()

    shape = from_config(args.config) if args.config else {"sliding": 0, "window": 0}
    for key in ("layers", "kv_heads", "head_dim"):
        if getattr(args, key) is not None:
            shape[key] = getattr(args, key)
        if not shape.get(key):
            parser.error(f"--{key.replace('_', '-')} is missing (not given or not in the config)")

    per_layer = 2 * shape["kv_heads"] * shape["head_dim"] * BYTES[args.dtype]
    per_token = shape["layers"] * per_layer
    fixed = shape["sliding"] * shape["window"] * per_layer

    print(f"{shape['layers']} full-attention layers, {shape['kv_heads']} KV heads, "
          f"head dim {shape['head_dim']}, {args.dtype}")
    print(f"KV cache per token: {per_token / 1024:.1f} KiB")
    if fixed:
        print(f"Sliding window layers: up to {fixed / GIB:.2f} GiB per sequence")
    if args.context:
        print(f"KV for {args.context:,} tokens: {(args.context * per_token + fixed) / GIB:.2f} GiB")
    if args.kv_gb:
        tokens = max(0, int((args.kv_gb * GIB - fixed) / per_token))
        print(f"Tokens that fit in {args.kv_gb} GiB: {tokens:,} (total for all requests)")


if __name__ == "__main__":
    main()
