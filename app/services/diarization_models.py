"""
说话人分离模型实现，仅供独立模型服务进程加载。
"""
import os
import subprocess
from typing import Dict, List, Optional, Tuple

import librosa
import numpy as np
import torch
from sklearn.cluster import AgglomerativeClustering

from app.utils.ffmpeg_utils import get_ffmpeg_bin


def _patch_torch_amp_compat() -> None:
    """兼容旧版 PyTorch，供新版 SpeechBrain 调用 `torch.amp.*`。"""
    amp_module = getattr(torch, "amp", None)
    cuda_amp_module = getattr(torch.cuda, "amp", None)
    if amp_module is None or cuda_amp_module is None:
        return

    if not hasattr(amp_module, "custom_fwd") and hasattr(cuda_amp_module, "custom_fwd"):
        amp_module.custom_fwd = cuda_amp_module.custom_fwd
    if not hasattr(amp_module, "custom_bwd") and hasattr(cuda_amp_module, "custom_bwd"):
        amp_module.custom_bwd = cuda_amp_module.custom_bwd


_patch_torch_amp_compat()
from speechbrain.pretrained import SpeakerRecognition


def convert_audio_to_wav(audio_path: str) -> str:
    """使用 ffmpeg 将音频转换为 WAV 格式。"""
    if audio_path.lower().endswith(".wav"):
        return audio_path

    wav_path = audio_path + ".wav"
    ffmpeg_bin = get_ffmpeg_bin()
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        audio_path,
        "-ar",
        "16000",
        "-ac",
        "1",
        "-vn",
        wav_path,
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode == 0 and os.path.exists(wav_path):
            return wav_path
        print(f"   ⚠️ ffmpeg 转换失败: {result.stderr[:200]}")
        return audio_path
    except Exception as exc:
        print(f"   ⚠️ ffmpeg 异常: {exc}")
        return audio_path


class BaseDiarizationModel:
    """说话人分离模型基类。"""

    def __init__(self):
        self.model = None
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    def _extract_segments_vad(
        self,
        audio_path: str,
        frame_duration: float = 0.02,
        step_duration: float = 0.01,
    ) -> List[Dict]:
        try:
            import webrtcvad

            vad = webrtcvad.Vad(2)
            vad.set_mode(2)
            waveform, sample_rate = librosa.load(audio_path, sr=32000)
            frame_samples = int(frame_duration * sample_rate)
            step_samples = int(step_duration * sample_rate)

            segments = []
            start = None
            for i in range(0, len(waveform) - frame_samples, step_samples):
                frame = waveform[i:i + frame_samples]
                if len(frame) < frame_samples:
                    break

                frame_int16 = (frame * 32767).astype(np.int16)
                is_speech = vad.is_speech(frame_int16.tobytes(), sample_rate)
                current_time = i / sample_rate

                if is_speech:
                    if start is None:
                        start = current_time
                elif start is not None:
                    segments.append({"start": start, "end": current_time})
                    start = None

            if start is not None:
                segments.append({"start": start, "end": len(waveform) / sample_rate})

            if not segments:
                return []

            merged = [segments[0]]
            for seg in segments[1:]:
                if seg["start"] - merged[-1]["end"] < 0.3:
                    merged[-1]["end"] = seg["end"]
                else:
                    merged.append(seg)
            return merged
        except Exception as exc:
            print(f"   ⚠️ WebRTC VAD 失败: {exc}，使用能量检测")
            return self._extract_segments_energy(audio_path)

    def _extract_segments_energy(
        self,
        audio_path: str,
        min_duration: float = 0.5,
        threshold: float = 0.02,
    ) -> List[Dict]:
        waveform, sample_rate = librosa.load(audio_path, sr=16000)
        frame_length = int(0.025 * sample_rate)
        hop_length = int(0.01 * sample_rate)

        energy = []
        for i in range(0, len(waveform) - frame_length, hop_length):
            frame = waveform[i:i + frame_length]
            energy.append(np.sum(frame ** 2))

        energy = np.array(energy)
        energy = energy / (np.max(energy) + 1e-8)
        energy_smooth = np.convolve(energy, np.ones(10) / 10, mode="same")
        is_speech = energy_smooth > threshold

        segments = []
        in_speech = False
        start = 0.0
        for i, speech in enumerate(is_speech):
            current_time = i * hop_length / sample_rate
            if speech and not in_speech:
                start = current_time
                in_speech = True
            elif not speech and in_speech:
                if current_time - start >= min_duration:
                    segments.append({"start": start, "end": current_time})
                in_speech = False

        total_duration = len(waveform) / sample_rate
        if in_speech and total_duration - start >= min_duration:
            segments.append({"start": start, "end": total_duration})

        return segments

    def _extract_embedding(
        self,
        audio_path: str,
        segments: List[Dict],
        segment_duration: float = 1.5,
        shift_duration: float = 0.75,
    ) -> Tuple[np.ndarray, List[float]]:
        self._load_model()

        embeddings = []
        timestamps = []
        for seg in segments:
            pos = seg["start"]
            while pos + segment_duration < seg["end"]:
                waveform, sr = librosa.load(
                    audio_path,
                    sr=16000,
                    offset=pos,
                    duration=segment_duration,
                )

                if len(waveform) >= 16000 * segment_duration * 0.5:
                    if sr != 16000:
                        waveform = librosa.resample(waveform, orig_sr=sr, target_sr=16000)

                    with torch.no_grad():
                        embedding = self._encode_waveform(waveform)
                    embeddings.append(embedding.squeeze().cpu().numpy())
                    timestamps.append(pos + segment_duration / 2)

                pos += shift_duration

        if embeddings:
            return np.array(embeddings), timestamps
        return np.array([]), []

    def _cluster_embeddings(
        self,
        embeddings: np.ndarray,
        num_speakers: Optional[int] = None,
        duration: float = 0,
        min_speakers: int = 1,
        max_speakers: int = 10,
    ) -> List[int]:
        if len(embeddings) == 0:
            return []

        if num_speakers is None:
            n_samples = len(embeddings)
            estimated_from_duration = max(1, int(duration / 45) + 1)
            estimated_from_samples = max(1, (n_samples // 20) + 1)
            base_estimate = min(estimated_from_duration, estimated_from_samples)

            if n_samples < 10:
                num_speakers = 1
            elif n_samples < 30:
                num_speakers = min(2, base_estimate + 1)
            elif n_samples < 100:
                num_speakers = min(3, base_estimate + 1)
            else:
                num_speakers = min(5, base_estimate + 2)

            num_speakers = max(min_speakers, min(num_speakers, max_speakers))

        clustering = AgglomerativeClustering(
            n_clusters=num_speakers,
            metric="cosine",
            linkage="average",
        )
        return clustering.fit_predict(embeddings)

    def _refine_labels(
        self,
        labels: List[int],
        timestamps: List[float],
        segments: List[Dict],
    ) -> List[Dict]:
        from collections import Counter

        result = []
        for seg in segments:
            seg_labels = [labels[i] for i, ts in enumerate(timestamps) if seg["start"] <= ts <= seg["end"]]
            if not seg_labels:
                continue

            most_common = Counter(seg_labels).most_common(1)[0][0]
            result.append(
                {
                    "start": round(seg["start"], 3),
                    "end": round(seg["end"], 3),
                    "speaker": f"SPEAKER_{most_common:02d}",
                }
            )

        return result

    def process(
        self,
        audio_path: str,
        num_speakers: Optional[int] = None,
        min_speakers: int = 1,
        max_speakers: int = 6,
    ) -> Dict:
        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"音频文件不存在: {audio_path}")

        audio_path = convert_audio_to_wav(audio_path)
        duration = librosa.get_duration(path=audio_path)
        segments = self._extract_segments_vad(audio_path)

        if not segments:
            return {
                "file_path": audio_path,
                "duration": duration,
                "segments": [],
                "speakers": [],
            }

        embeddings, timestamps = self._extract_embedding(audio_path, segments)
        if len(embeddings) == 0:
            return {
                "file_path": audio_path,
                "duration": duration,
                "segments": [
                    {"start": s["start"], "end": s["end"], "speaker": "SPEAKER_00"}
                    for s in segments
                ],
                "speakers": ["SPEAKER_00"],
            }

        labels = self._cluster_embeddings(
            embeddings,
            num_speakers=num_speakers,
            duration=duration,
            min_speakers=min_speakers,
            max_speakers=max_speakers,
        )
        result_segments = self._refine_labels(labels, timestamps, segments)
        speakers = sorted({seg["speaker"] for seg in result_segments})

        return {
            "file_path": audio_path,
            "duration": duration,
            "segments": result_segments,
            "speakers": speakers,
        }

    def _load_model(self):
        raise NotImplementedError

    def _encode_waveform(self, waveform: np.ndarray):
        raise NotImplementedError


class SpeakerDiarizationModel(BaseDiarizationModel):
    """SpeechBrain ECAPA 说话人分离模型。"""

    def __init__(self, model_type: str = "ecapa"):
        super().__init__()
        self.model_type = model_type
        print(f"🔧 初始化 SpeechBrain 说话人分离模型，设备: {self.device}")

    def _load_model(self):
        if self.model is not None:
            return
        print("📥 加载 SpeechBrain 说话人分离模型...")
        self.model = SpeakerRecognition.from_hparams(
            source="speechbrain/spkrec-ecapa-voxceleb",
            savedir="cache/speechbrain_ecapa",
            run_opts={"device": str(self.device)},
        )
        print(f"✅ SpeechBrain 模型加载完成: {self.model_type}")

    def _encode_waveform(self, waveform: np.ndarray):
        return self.model.encode_batch(torch.tensor(waveform, device=self.device).unsqueeze(0))


class CamPlusPlusDiarizationModel(BaseDiarizationModel):
    """Cam++ 兼容模型实现。"""

    def __init__(self, model_path: Optional[str] = None):
        super().__init__()
        self.model_path = model_path
        print(f"🔧 Cam++ 说话人分离模型已准备，设备: {self.device}")

    def _load_model(self):
        if self.model is not None:
            return
        print("📥 加载 Cam++ 模型（复用 SpeechBrain 缓存）...")
        cache_dir = "cache/speechbrain_ecapa"
        os.makedirs(cache_dir, exist_ok=True)
        self.model = SpeakerRecognition.from_hparams(
            source="speechbrain/spkrec-ecapa-voxceleb",
            savedir=cache_dir,
            run_opts={"device": str(self.device)},
        )
        print("✅ Cam++ 模型加载完成（当前实现复用 SpeechBrain ECAPA-TDNN）")

    def _encode_waveform(self, waveform: np.ndarray):
        return self.model.encode_batch(torch.tensor(waveform, device=self.device).unsqueeze(0))
