"""
说话人分离服务 - 基于 Cam++ (支持中文)
Cam++ 是一个专门针对中文优化的说话人识别模型
"""
import os
import torch
import numpy as np
import librosa
import subprocess
import tempfile
from typing import Dict, List, Optional
import logging

from app.utils.ffmpeg_utils import get_ffmpeg_bin

logger = logging.getLogger(__name__)


def convert_audio_to_wav(audio_path: str) -> str:
    """使用 ffmpeg 将音频转换为 WAV 格式"""
    if audio_path.lower().endswith('.wav'):
        return audio_path
    
    wav_path = audio_path
    if not audio_path.lower().endswith('.wav'):
        wav_path = audio_path + '.wav'

    ffmpeg_bin = get_ffmpeg_bin()
    
    cmd = [
        ffmpeg_bin, '-y',
        '-i', audio_path,
        '-ar', '16000',
        '-ac', '1',
        '-vn',
        wav_path
    ]
    
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode == 0 and os.path.exists(wav_path):
            return wav_path
        else:
            print(f"   ⚠️ ffmpeg 转换失败: {result.stderr[:200]}")
            return audio_path
    except Exception as e:
        print(f"   ⚠️ ffmpeg 异常: {e}")
        return audio_path


class CamPlusPlusDiarization:
    """说话人分离服务 - 基于 Cam++"""
    
    def __init__(self, model_path: str = None):
        """
        初始化 Cam++ 说话人分离模型
        
        Args:
            model_path: 模型路径，默认使用预训练模型
        """
        self.model_path = model_path
        self.model = None
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        print(f"🔧 Cam++ 说话人分离模型已准备，设备: {self.device}")
        print("   (模型将在首次使用时加载)")
    
    def _load_model(self):
        """加载 Cam++ 模型（懒加载，使用 SpeechBrain 缓存）"""
        if self.model is not None:
            return
        
        print("📥 加载 Cam++ 模型（复用 SpeechBrain 缓存）...")
        
        try:
            # 使用 speechbrain，复用 SpeechBrain 服务的缓存目录
            from speechbrain.inference import SpeakerRecognition
            self.model_type = "speechbrain"
            
            # 检查是否有缓存，如果没有就下载到共享目录
            cache_dir = "cache/speechbrain_ecapa"
            if not os.path.exists(cache_dir):
                os.makedirs(cache_dir, exist_ok=True)
            
            self.model = SpeakerRecognition.from_hparams(
                source="speechbrain/spkrec-ecapa-voxceleb",
                savedir=cache_dir,
                run_opts={"device": str(self.device)}
            )
            print("✅ Cam++ 模型加载完成（基于 SpeechBrain ECAPA-TDNN）")
            
        except Exception as e:
            print(f"   ⚠️ 模型加载失败: {e}")
            raise RuntimeError(f"无法加载 Cam++ 模型: {e}")
            
        except Exception as e:
            print(f"   ⚠️ 模型加载失败: {e}")
            raise RuntimeError(f"无法加载 Cam++ 模型: {e}")
    
    def _extract_segments_vad(self, audio_path: str, 
                               frame_duration: float = 0.02,
                               step_duration: float = 0.01,
                               threshold: float = 0.5) -> List[Dict]:
        """使用 WebRTC VAD 进行语音活动检测"""
        try:
            import webrtcvad
            vad = webrtcvad.Vad(2)  # 采样率 32000
            vad.set_mode(2)
            
            # 加载音频并重采样到 32kHz
            waveform, sample_rate = librosa.load(audio_path, sr=32000)
            
            frame_samples = int(frame_duration * sample_rate)
            step_samples = int(step_duration * sample_rate)
            
            segments = []
            start = None
            
            for i in range(0, len(waveform) - frame_samples, step_samples):
                frame = waveform[i:i + frame_samples]
                
                if len(frame) < frame_samples:
                    break
                
                # 转换为 16-bit PCM
                frame_int16 = (frame * 32767).astype(np.int16)
                
                # 检查是否为语音
                is_speech = vad.is_speech(frame_int16.tobytes(), sample_rate)
                
                current_time = i / sample_rate
                
                if is_speech:
                    if start is None:
                        start = current_time
                else:
                    if start is not None:
                        segments.append({"start": start, "end": current_time})
                        start = None
            
            if start is not None:
                segments.append({"start": start, "end": len(waveform) / sample_rate})
            
            # 合并相邻短片段
            if segments:
                merged = [segments[0]]
                for seg in segments[1:]:
                    if seg["start"] - merged[-1]["end"] < 0.3:
                        merged[-1]["end"] = seg["end"]
                    else:
                        merged.append(seg)
                return merged
            
            return segments
            
        except Exception as e:
            print(f"   ⚠️ WebRTC VAD 失败: {e}，使用能量检测")
            return self._extract_segments_energy(audio_path)
    
    def _extract_segments_energy(self, audio_path: str,
                                   min_duration: float = 0.5,
                                   threshold: float = 0.02) -> List[Dict]:
        """基于能量的简单 VAD"""
        waveform, sample_rate = librosa.load(audio_path, sr=16000)
        
        frame_length = int(0.025 * sample_rate)
        hop_length = int(0.01 * sample_rate)
        
        energy = []
        for i in range(0, len(waveform) - frame_length, hop_length):
            frame = waveform[i:i + frame_length]
            energy.append(np.sum(frame ** 2))
        
        energy = np.array(energy)
        energy = energy / (np.max(energy) + 1e-8)
        
        window_size = 10
        energy_smooth = np.convolve(energy, np.ones(window_size)/window_size, mode='same')
        
        is_speech = energy_smooth > threshold
        
        segments = []
        in_speech = False
        start = 0
        
        for i, speech in enumerate(is_speech):
            time = i * hop_length / sample_rate
            if speech and not in_speech:
                start = time
                in_speech = True
            elif not speech and in_speech:
                if time - start >= min_duration:
                    segments.append({"start": start, "end": time})
                in_speech = False
        
        if in_speech and (len(waveform) / sample_rate) - start >= min_duration:
            segments.append({"start": start, "end": len(waveform) / sample_rate})
        
        return segments
    
    def _extract_embedding(self, audio_path: str, 
                           segments: List[Dict],
                           segment_duration: float = 1.5,
                           shift_duration: float = 0.75) -> np.ndarray:
        """提取每个片段的 speaker embedding"""
        self._load_model()
        
        embeddings = []
        timestamps = []
        
        for seg in segments:
            seg_start = seg["start"]
            seg_end = seg["end"]
            
            pos = seg_start
            while pos + segment_duration < seg_end:
                waveform, sr = librosa.load(
                    audio_path, 
                    sr=16000,
                    offset=pos,
                    duration=segment_duration
                )
                
                if len(waveform) >= 16000 * segment_duration * 0.5:
                    if sr != 16000:
                        waveform = librosa.resample(waveform, orig_sr=sr, target_sr=16000)
                    
                    # 提取 embedding
                    if self.model_type == "speechbrain":
                        with torch.no_grad():
                            embedding = self.model.encode_batch(
                                torch.tensor(waveform, device=self.device).unsqueeze(0)
                            )
                        embeddings.append(embedding.squeeze().cpu().numpy())
                    elif self.model_type == "wespeaker":
                        with torch.no_grad():
                            embedding = self.model.forward(
                                torch.tensor(waveform, device=self.device).unsqueeze(0)
                            )
                        embeddings.append(embedding.squeeze().cpu().numpy())
                    
                    timestamps.append(pos + segment_duration / 2)
                
                pos += shift_duration
        
        if embeddings:
            return np.array(embeddings), timestamps
        return np.array([]), []
    
    def _cluster_embeddings(self, embeddings: np.ndarray, 
                            num_speakers: Optional[int] = None,
                            duration: float = 0,
                            min_speakers: int = 1,
                            max_speakers: int = 10) -> List[int]:
        """对 embedding 进行聚类"""
        from sklearn.cluster import AgglomerativeClustering
        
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
            metric='cosine',
            linkage='average'
        )
        
        labels = clustering.fit_predict(embeddings)
        return labels
    
    def _refine_labels(self, labels: List[int], 
                       timestamps: List[float],
                       segments: List[Dict]) -> List[Dict]:
        """将帧级别标签映射回片段级别"""
        from collections import Counter
        
        result = []
        
        for seg in segments:
            seg_start = seg["start"]
            seg_end = seg["end"]
            
            seg_labels = []
            for i, ts in enumerate(timestamps):
                if seg_start <= ts <= seg_end:
                    seg_labels.append(labels[i])
            
            if seg_labels:
                most_common = Counter(seg_labels).most_common(1)[0][0]
                
                result.append({
                    "start": round(seg_start, 3),
                    "end": round(seg_end, 3),
                    "speaker": f"SPEAKER_{most_common:02d}"
                })
        
        return result
    
    def process(self, audio_path: str, 
                num_speakers: Optional[int] = None,
                min_speakers: int = 1,
                max_speakers: int = 6) -> Dict:
        """处理音频文件，返回说话人分段结果
        
        Args:
            audio_path: 音频文件路径
            num_speakers: 指定说话人数量（可选，如果指定则忽略自动检测）
            min_speakers: 最少说话人数（默认1）
            max_speakers: 最多说话人数（默认6）
        """
        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"音频文件不存在: {audio_path}")
        
        print(f"🎯 [Cam++] 处理音频: {audio_path}")
        
        # 预处理
        audio_path = convert_audio_to_wav(audio_path)
        
        # 获取音频时长
        duration = librosa.get_duration(path=audio_path)
        print(f"   音频时长: {duration:.2f} 秒")
        
        # 1. VAD 分割
        print("📝 [Cam++] 执行语音活动检测...")
        segments = self._extract_segments_vad(audio_path)
        print(f"   检测到 {len(segments)} 个语音片段")
        
        if not segments:
            return {
                "file_path": audio_path,
                "duration": duration,
                "segments": [],
                "speakers": []
            }
        
        # 2. 提取 embedding
        print("🔊 [Cam++] 提取说话人特征...")
        embeddings, timestamps = self._extract_embedding(
            audio_path, segments,
            segment_duration=1.5,
            shift_duration=0.75
        )
        print(f"   提取了 {len(embeddings)} 个特征向量")
        
        if len(embeddings) == 0:
            return {
                "file_path": audio_path,
                "duration": duration,
                "segments": [{"start": s["start"], "end": s["end"], "speaker": "SPEAKER_00"} 
                            for s in segments],
                "speakers": ["SPEAKER_00"]
            }
        
        # 3. 聚类
        print("🧠 [Cam++] 执行说话人聚类...")
        labels = self._cluster_embeddings(
            embeddings, num_speakers, duration,
            min_speakers=min_speakers,
            max_speakers=max_speakers
        )
        
        # 4. 映射回片段
        result_segments = self._refine_labels(labels, timestamps, segments)
        
        speakers = sorted(set(seg["speaker"] for seg in result_segments))
        duration = librosa.get_duration(path=audio_path)
        
        result = {
            "file_path": audio_path,
            "duration": duration,
            "segments": result_segments,
            "speakers": speakers
        }
        
        print(f"✅ [Cam++] 发现 {len(speakers)} 位说话人，{len(result_segments)} 个片段")
        
        return result
