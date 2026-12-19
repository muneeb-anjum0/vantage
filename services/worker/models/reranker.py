import logging
import os
import threading
import time

from services.worker.runtime import GPU_LOCK, MODELS_READY

MODEL = None
MODEL_DEVICE = 'cpu'
LOAD_LOCK = threading.Lock()


def prepare():
    global MODEL, MODEL_DEVICE
    if MODEL is not None or not MODELS_READY.is_set() or not LOAD_LOCK.acquire(False):
        return
    try:
        import torch
        from sentence_transformers import CrossEncoder
        from services.worker.models import registry

        device = 'cuda:0' if registry.CUDA_ACTIVE and torch.cuda.is_available() else 'cpu'
        with GPU_LOCK:
            if MODEL is not None:
                return
            if device.startswith('cuda'):
                from services.worker.telemetry import snapshot
                torch.cuda.empty_cache()
                if snapshot()['vram_used_mb'] + 800 > 5.2 * 1024:
                    return
            options = {'device': device, 'max_length': 64 if device.startswith('cuda') else 192, 'cache_dir': '/cache/reranker/hub'}
            if device.startswith('cuda'):
                options['automodel_args'] = {'torch_dtype': torch.float16}
            name = os.getenv('RERANKER_MODEL', 'BAAI/bge-reranker-base')
            try:
                model = CrossEncoder(name, local_files_only=True, **options)
            except OSError:
                options['cache_dir'] = os.getenv('HF_HOME', '/cache/huggingface')
                model = CrossEncoder(name, **options)
            model.model.eval()
            with torch.inference_mode():
                model.predict(
                    [('Startup relevance check', 'Retrieved article evidence.')] * 2,
                    batch_size=2,
                    show_progress_bar=False,
                )
            MODEL, MODEL_DEVICE = model, device
            if device.startswith('cuda'):
                torch.cuda.empty_cache()
    except Exception as exc:
        logging.warning('Reranker setup failed: %s', type(exc).__name__)
    finally:
        LOAD_LOCK.release()


def score(query, passages):
    if MODEL is None:
        return None
    if not GPU_LOCK.acquire(timeout=40):
        return None
    try:
        import torch
        start = time.perf_counter()
        with torch.inference_mode():
            values = MODEL.predict(
                [(query, passage) for passage in passages],
                batch_size=min(32 if MODEL_DEVICE.startswith("cuda") else 12, len(passages)),
                show_progress_bar=False,
                convert_to_numpy=True,
                activation_fct=torch.nn.Identity(),
            )
        return {
            'scores': [float(value) for value in values],
            'inference_ms': round((time.perf_counter() - start) * 1000, 2),
            'backend': 'gpu' if MODEL_DEVICE.startswith('cuda') else 'cpu',
        }
    finally:
        GPU_LOCK.release()
