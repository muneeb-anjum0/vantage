# A spare Razer, with a second job

[Back to the project](../README.md) · [Run the stack](operations-and-api.md#run-and-upgrade) · [AI budget](architecture-and-rag.md#models-and-trade-offs)

This started with a laptop that still worked perfectly well, but no longer needed
to be the everyday machine. The Core i7-8750H, 16 GB DDR4 and GTX 1060 6 GB made it
a good little local compute node. Ubuntu Server took over the quiet background
work; Fedora stayed the machine I actually sit in front of.

Connect over a trusted LAN or Tailscale. Use your own host alias and account.
The browser connects on port 8000. The app has no login layer, so keep its
listener behind a private network or an authenticated proxy.

Before running a laptop with the lid closed, check that the hinge vents
have space and that your host power settings keep it awake. The files under
`infra/systemd/` are optional templates. Driver support for locking clocks
or changing power limits varies by device. Check the result with `nvidia-smi`
before relying on a tuning setting.

## Give Docker access to CUDA

Install Docker Engine, the Compose plugin, a working NVIDIA driver and NVIDIA
Container Toolkit before starting the project. Check the host first, then the same
runtime image used by the worker:

```bash
nvidia-smi
docker compose version
docker run --rm --gpus all pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime nvidia-smi
```

If the host sees the GPU and the container does not, inspect the toolkit/runtime
configuration before debugging the Python models. The GPU overlay reserves one NVIDIA GPU for `gpu-worker`. The API sends query
embeddings and reranking requests to that worker, which also owns CPU fallback models.

The driver advertises CUDA 13 compatibility, while the worker deliberately uses
PyTorch 2.5.1 with a CUDA 12.4 runtime for Pascal compatibility. The worker base
provides Python 3.11. API and scraper containers use Python 3.12.

The RAM budget leaves space for the rest of the laptop:

| Container | Memory cap |
|---|---:|
| postgres | 3 GiB |
| redis | 512 MiB |
| scraper | 1.5 GiB |
| gpu-worker | 10 GiB |
| api | 2 GiB |
| Combined | 17 GiB in configured limits |

Compose also sets swap limits equal to those caps. Persistent volumes keep the
database and model downloads across restarts. Start the stack with the
[operations guide](operations-and-api.md#run-and-upgrade), then inspect actual memory
and temperatures instead of assuming the caps make every workload comfortable.

## Remote access

Set `VANTAGE_SSH_TARGET` to an SSH alias or a user and hostname that you control.
Set `VANTAGE_URL` to the LAN or Tailscale URL including port 8000.

```bash
ssh "$VANTAGE_SSH_TARGET"
curl -fsS "${VANTAGE_URL%/}/health"
```

Once you are connected, change to your checkout and use the Compose
commands in the [operations guide](operations-and-api.md#run-and-upgrade).
