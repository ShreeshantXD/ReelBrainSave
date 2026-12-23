import threading
from pathlib import Path

from .config import get_settings

_models: dict[tuple, object] = {}
_lock = threading.Lock()


def transcribe(audio_path: Path) -> str:
    settings = get_settings()
    backend = settings.asr_backend
    if backend == "parakeet":
        return _transcribe_parakeet(audio_path)
    if backend == "whisper":
        return _transcribe_whisper(audio_path)
    if backend == "none":
        return ""
    raise RuntimeError(f"Unknown ASR_BACKEND '{backend}' (use parakeet, whisper or none)")


def _transcribe_parakeet(audio_path: Path) -> str:
    settings = get_settings()
    key = ("parakeet", settings.parakeet_model, settings.parakeet_quantization)
    with _lock:
        model = _models.get(key)
        if model is None:
            try:
                import onnx_asr
            except ImportError as exc:
                raise RuntimeError("onnx-asr is not installed (pip install 'onnx-asr[cpu,hub]')") from exc
            kwargs = {}
            if settings.parakeet_quantization:
                kwargs["quantization"] = settings.parakeet_quantization
            model = onnx_asr.load_model(settings.parakeet_model, **kwargs)
            _models[key] = model
    text = model.recognize(str(audio_path))
    return (text or "").strip()


def _transcribe_whisper(audio_path: Path) -> str:
    settings = get_settings()
    key = ("whisper", settings.whisper_model)
    with _lock:
        model = _models.get(key)
        if model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise RuntimeError("faster-whisper is not installed (pip install faster-whisper)") from exc
            model = WhisperModel(settings.whisper_model, device="cpu", compute_type="int8")
            _models[key] = model
    segments, _info = model.transcribe(str(audio_path), vad_filter=True)
    return " ".join(segment.text.strip() for segment in segments if segment.text.strip()).strip()
