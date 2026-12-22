# Sharing one GPU between services

## Modes, not slices

Define a few named modes (`llm`, `comfy`, `tts`) and let one own the card at a time. A mode switch should:

1. Do nothing if that mode is already running and healthy.
2. Stop every other GPU service and wait for it to exit.
3. Check free VRAM. If it's short, stop and print the processes holding it. Don't start and hope.
4. Start the service.
5. Wait until its port answers a real request, with a timeout.

Run two services together only when both are small and their combined **peak** use fits. Peak means under load, not idle.

Switching interrupts whoever is using the card, so confirm with the user first if the current service is shared.

## Traps

**Services that load on first request.** They sit at 0 GB, let another model take the card, then fail or cause a failure when a request arrives. Load at startup, or treat the service as holding its full VRAM all the time.

**Automatic restarts.** `restart: unless-stopped` can bring back whatever ran before a reboot and race other services for VRAM. It also retries an impossible config forever, which looks like a hang. Use `restart: "no"` for GPU containers and start one chosen mode at boot.

**systemd units that start together but don't stop together.** `Wants=` only starts the other unit. If a wrapper has a separate engine unit, add this to the engine so that stopping the wrapper also stops it:

```ini
[Unit]
PartOf=my-wrapper.service
```

**Stop timeouts.** Docker kills a container after 10 seconds. ComfyUI can need longer, and a killed process may leave VRAM allocated for a while. Use `docker stop -t 30`, then check `nvidia-smi`.

**ComfyUI looks idle.** It takes VRAM when a workflow runs, then keeps models cached. Budget for the workflow's peak.

**Small helpers keep a context open.** A process with a few hundred MB may be a server that is not working at the moment. Ask the service for its state instead of guessing from `nvidia-smi`.

## Unloading when idle

If stopping the server is the only way to unload, an idle timer makes the next request fail while the model reloads. Use an explicit switch, or an engine that reloads on demand such as Ollama with `keep_alive`.

## Driver missing after an update

On Ubuntu, unattended upgrades can install a new kernel before the matching prebuilt NVIDIA module. After the reboot, `nvidia-smi` fails and every GPU service is down.

```bash
uname -r
dpkg -l | grep linux-modules-nvidia
```

If there's no module for the running kernel, install `linux-modules-nvidia-<driver version>-$(uname -r)` (add `-open` after the version if you use the open driver), run `sudo modprobe nvidia`, and restart the GPU service. To stop it from happening again, hold the kernel and NVIDIA packages with `apt-mark hold` and update them together on purpose. Held packages get no security updates, so agree on a schedule with the user.

These commands change the system. Show them to the user before running them.
