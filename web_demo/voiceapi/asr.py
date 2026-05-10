from typing import *
import logging
import time
import sherpa_onnx
import os
import asyncio
import numpy as np
import threading

logger = logging.getLogger(__file__)
_asr_engines = {}


class ASRResult:
    def __init__(self, text: str, finished: bool, idx: int):
        self.text = text
        self.finished = finished
        self.idx = idx

    def to_dict(self):
        return {"text": self.text, "finished": self.finished, "idx": self.idx}

class ASRStream:
    def __init__(
        self,
        recognizer: Union[sherpa_onnx.OnlineRecognizer | sherpa_onnx.OfflineRecognizer],
        sample_rate: int,
        vad_engine=None,
    ) -> None:
        self.recognizer = recognizer
        self.vad_engine = vad_engine
        self.inbuf = asyncio.Queue()
        self.outbuf = asyncio.Queue()
        self.sample_rate = sample_rate
        self.is_closed = False
        self.online = isinstance(recognizer, sherpa_onnx.OnlineRecognizer)

    async def start(self):
        if self.online:
            asyncio.create_task(self.run_online())
        else:
            asyncio.create_task(self.run_offline())

    async def run_online(self):
        stream = self.recognizer.create_stream()
        last_result = ""
        segment_id = 0
        while not self.is_closed:
            samples = await self.inbuf.get()
            if samples is None:
                break

            if isinstance(samples, str) and samples == "vad":
                result = self.recognizer.get_result(stream).strip()
                if result and result != last_result:
                    self.outbuf.put_nowait(ASRResult(result, True, segment_id))
                    segment_id += 1
                last_result = ""
                self.outbuf.put_nowait(
                    ASRResult("", True, -1))
                self.recognizer.reset(stream)
                continue

            stream.accept_waveform(self.sample_rate, samples)
            while self.recognizer.is_ready(stream):
                self.recognizer.decode_stream(stream)

            is_endpoint = self.recognizer.is_endpoint(stream)
            result = self.recognizer.get_result(stream)

            if result and (last_result != result):
                last_result = result
                self.outbuf.put_nowait(
                    ASRResult(result, False, segment_id))

            if is_endpoint:
                if result:
                    self.outbuf.put_nowait(
                        ASRResult(result, True, segment_id))
                    segment_id += 1
                    last_result = ""
                self.recognizer.reset(stream)

    def _drain_offline_vad_results(self, vad, segment_id: int) -> int:
        while not vad.empty():
            stream = self.recognizer.create_stream()
            stream.accept_waveform(self.sample_rate, vad.front.samples)
            vad.pop()
            self.recognizer.decode_stream(stream)

            result = stream.result.text.strip()
            if result:
                self.outbuf.put_nowait(ASRResult(result, True, segment_id))
                segment_id += 1
        return segment_id

    def _force_flush_offline_vad(self, vad) -> None:
        flush = getattr(vad, "flush", None)
        if callable(flush):
            try:
                flush()
                return
            except Exception:
                logger.debug("asr: vad.flush() failed, falling back to silence padding", exc_info=True)

        silence_duration_seconds = 0.4
        silence = np.zeros(int(self.sample_rate * silence_duration_seconds), dtype=np.float32)
        try:
            vad.accept_waveform(silence)
        except Exception:
            logger.debug("asr: failed to pad silence into offline VAD", exc_info=True)

    async def run_offline(self):
        vad = self.vad_engine
        if vad is None:
            logger.warning("asr: offline recognizer started without VAD engine")
            return

        segment_id = 0
        while not self.is_closed:
            samples = await self.inbuf.get()
            if samples is None:
                break

            if isinstance(samples, str) and samples == "vad":
                self._force_flush_offline_vad(vad)
                segment_id = self._drain_offline_vad_results(vad, segment_id)
                self.outbuf.put_nowait(ASRResult("", True, -1))
                reset = getattr(vad, "reset", None)
                if callable(reset):
                    try:
                        reset()
                    except Exception:
                        logger.debug("asr: vad.reset() failed after manual flush", exc_info=True)
                continue

            vad.accept_waveform(samples)
            segment_id = self._drain_offline_vad_results(vad, segment_id)

    async def close(self):
        self.is_closed = True
        self.inbuf.put_nowait(None)
        self.outbuf.put_nowait(None)

    async def write(self, pcm_bytes: bytes):
        pcm_data = np.frombuffer(pcm_bytes, dtype=np.int16)
        samples = pcm_data.astype(np.float32) / 32768.0
        self.inbuf.put_nowait(samples)

    async def vad_touched(self):
        samples = "vad"
        self.inbuf.put_nowait(samples)

    async def read(self) -> ASRResult:
        return await self.outbuf.get()


def _normalize_models_root(models_root: str) -> str:
    return os.path.abspath(os.path.expanduser(str(models_root or "")))


def _build_asr_cache_key(samplerate: int, args) -> tuple:
    return (
        getattr(args, "asr_model", ""),
        _normalize_models_root(getattr(args, "models_root", "")),
        getattr(args, "asr_provider", "cpu"),
        int(getattr(args, "threads", 1)),
        int(samplerate),
        getattr(args, "asr_lang", ""),
    )


def create_zipformer(samplerate: int, args) -> sherpa_onnx.OnlineRecognizer:
    d = os.path.join(
        args.models_root, 'sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20')
    if not os.path.exists(d):
        raise ValueError(f"asr: model not found {d}")

    encoder = os.path.join(d, "encoder-epoch-99-avg-1.onnx")
    decoder = os.path.join(d, "decoder-epoch-99-avg-1.onnx")
    joiner = os.path.join(d, "joiner-epoch-99-avg-1.onnx")
    tokens = os.path.join(d, "tokens.txt")

    recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=tokens,
        encoder=encoder,
        decoder=decoder,
        joiner=joiner,
        provider=args.asr_provider,
        num_threads=args.threads,
        sample_rate=samplerate,
        feature_dim=80,
        enable_endpoint_detection=True,
        rule1_min_trailing_silence=2.4,
        rule2_min_trailing_silence=1.2,
        rule3_min_utterance_length=20,  # it essentially disables this rule
    )
    return recognizer


def create_sensevoice(samplerate: int, args) -> sherpa_onnx.OfflineRecognizer:
    d = os.path.join(args.models_root,
                     'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17')

    if not os.path.exists(d):
        raise ValueError(f"asr: model not found {d}")

    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=os.path.join(d, 'model.onnx'),
        tokens=os.path.join(d, 'tokens.txt'),
        num_threads=args.threads,
        sample_rate=samplerate,
        use_itn=True,
        debug=0,
        language=args.asr_lang,
    )
    return recognizer


def create_paraformer_trilingual(samplerate: int, args) -> sherpa_onnx.OnlineRecognizer:
    d = os.path.join(
        args.models_root, 'sherpa-onnx-paraformer-trilingual-zh-cantonese-en')
    if not os.path.exists(d):
        raise ValueError(f"asr: model not found {d}")

    recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
        paraformer=os.path.join(d, 'model.onnx'),
        tokens=os.path.join(d, 'tokens.txt'),
        num_threads=args.threads,
        sample_rate=samplerate,
        debug=0,
        provider=args.asr_provider,
    )
    return recognizer


def create_paraformer_en(samplerate: int, args) -> sherpa_onnx.OnlineRecognizer:
    d = os.path.join(
        args.models_root, 'sherpa-onnx-paraformer-en')
    if not os.path.exists(d):
        raise ValueError(f"asr: model not found {d}")

    recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
        paraformer=os.path.join(d, 'model.onnx'),
        tokens=os.path.join(d, 'tokens.txt'),
        num_threads=args.threads,
        sample_rate=samplerate,
        use_itn=True,
        debug=0,
        provider=args.asr_provider,
    )
    return recognizer


def create_whisper(samplerate: int, args) -> sherpa_onnx.OfflineRecognizer:
    # Assuming model name like 'whisper-tiny.en', 'whisper-medium', etc.
    # and a directory structure like 'sherpa-onnx-whisper-tiny.en'
    model_dir_name = f'sherpa-onnx-{args.asr_model}'
    d = os.path.join(args.models_root, model_dir_name)
    if not os.path.exists(d):
        raise ValueError(f"asr: model not found {d}")

    # Extract the base model name (e.g., 'medium.en', 'tiny')
    base_model_name = args.asr_model.replace('whisper-', '', 1)

    # Construct filenames using the base name
    # TODO: Decide whether to use int8 quantized models if available.
    #       This example prioritizes non-quantized models first.
    encoder_path = os.path.join(d, f'{base_model_name}-encoder.onnx')
    decoder_path = os.path.join(d, f'{base_model_name}-decoder.onnx')
    tokens_path = os.path.join(d, f'{base_model_name}-tokens.txt')  # Adjusted tokens filename too

    # Fallback to int8 models if non-quantized don't exist
    if not os.path.exists(encoder_path):
        encoder_path = os.path.join(d, f'{base_model_name}-encoder.int8.onnx')
    if not os.path.exists(decoder_path):
        decoder_path = os.path.join(d, f'{base_model_name}-decoder.int8.onnx')

    # Check if model files exist after potential fallback
    if not os.path.exists(encoder_path):
        raise ValueError(f"asr: encoder model not found at {encoder_path}")
    if not os.path.exists(decoder_path):
        raise ValueError(f"asr: decoder model not found at {decoder_path}")
    if not os.path.exists(tokens_path):
        raise ValueError(f"asr: tokens file not found at {tokens_path}")

    # Assuming a factory function like this exists in sherpa-onnx
    # --- IMPORTANT: Verify this factory function and parameters ---
    recognizer = sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=encoder_path,
        decoder=decoder_path,
        tokens=tokens_path,
        num_threads=args.threads,
        language=args.asr_lang or "",  # Whisper might need language hint
        task="transcribe",  # or "translate"
        debug=0,
        provider=args.asr_provider,
    )
    return recognizer


def load_asr_engine(samplerate: int, args) -> tuple[sherpa_onnx.OnlineRecognizer, Any]:
    cache_key = _build_asr_cache_key(samplerate, args)
    cache_engine = _asr_engines.get(("engine", cache_key))
    cache_vad = _asr_engines.get(("vad", cache_key))
    if cache_engine:
        return cache_engine, cache_vad

    if args.asr_model == 'zipformer-bilingual':
        cache_engine = create_zipformer(samplerate, args)
        cache_vad = None
    elif args.asr_model == 'sensevoice':
        cache_engine = create_sensevoice(samplerate, args)
        cache_vad = load_vad_engine(samplerate, args)
    elif args.asr_model == 'paraformer-trilingual':
        cache_engine = create_paraformer_trilingual(samplerate, args)
        cache_vad = load_vad_engine(samplerate, args)
    elif args.asr_model == 'paraformer-en':
        cache_engine = create_paraformer_en(samplerate, args)
        cache_vad = load_vad_engine(samplerate, args)
    elif args.asr_model.startswith('whisper-'):
        cache_engine = create_whisper(samplerate, args)
        cache_vad = load_vad_engine(samplerate, args)  # Use VAD for offline processing
    else:
        raise ValueError(f"asr: unknown model {args.asr_model}")
    _asr_engines[("engine", cache_key)] = cache_engine
    _asr_engines[("vad", cache_key)] = cache_vad
    return cache_engine, cache_vad


def load_vad_engine(samplerate: int, args, min_silence_duration: float = 0.25, buffer_size_in_seconds: int = 100) -> sherpa_onnx.VoiceActivityDetector:
    config = sherpa_onnx.VadModelConfig()
    d = os.path.join(args.models_root, 'silero_vad')
    if not os.path.exists(d):
        raise ValueError(f"vad: model not found {d}")

    config.silero_vad.model = os.path.join(d, 'silero_vad.onnx')
    config.silero_vad.min_silence_duration = min_silence_duration
    config.sample_rate = samplerate
    config.provider = args.asr_provider
    config.num_threads = args.threads

    vad = sherpa_onnx.VoiceActivityDetector(
        config,
        buffer_size_in_seconds=buffer_size_in_seconds)
    return vad


async def start_asr_stream(samplerate: int, args) -> ASRStream:
    """
    Start a ASR stream
    """
    # 获取全局共享的ASR引擎
    asr_engine = ASREngineManager.get_engine()
    vad_engine = ASREngineManager.get_vad()

    stream = ASRStream(asr_engine, samplerate, vad_engine=vad_engine)
    await stream.start()
    return stream

# 1. 全局模型管理类
class ASREngineManager:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if not cls._instance:
                cls._instance = super().__new__(cls)
                cls._instance.engine = None
                cls._instance.vad = None
                cls._instance.signature = None
            return cls._instance

    @classmethod
    def initialize(cls, samplerate, args):
        instance = cls()
        signature = _build_asr_cache_key(samplerate, args)
        if instance.engine is not None and instance.signature == signature:
            return
        instance.reset(cleanup_engine=False)
        instance.engine, instance.vad = load_asr_engine(samplerate, args)
        instance.signature = signature

    @classmethod
    def get_engine(cls):
        instance = cls()  # 确保实例存在
        return instance.engine  # 安全访问属性

    @classmethod
    def get_vad(cls):
        instance = cls()
        return instance.vad

    @classmethod
    def reset(cls, cleanup_engine: bool = False):
        instance = cls()
        engine = getattr(instance, "engine", None)
        signature = getattr(instance, "signature", None)
        if cleanup_engine and engine is not None:
            cleanup = getattr(engine, "cleanup", None)
            if callable(cleanup):
                try:
                    cleanup()
                except Exception:
                    logger.debug("asr: engine cleanup failed during reset", exc_info=True)
            if signature is not None:
                _asr_engines.pop(("engine", signature), None)
                _asr_engines.pop(("vad", signature), None)
        instance.engine = None
        instance.vad = None
        instance.signature = None
