"""
语音识别服务 - 基于 SenseVoice（复用已部署服务）
"""
import os
import requests
import subprocess
import tempfile
import shutil
from typing import Dict, List
import logging

from app.utils.ffmpeg_utils import get_ffmpeg_bin

logger = logging.getLogger(__name__)


def convert_audio_to_wav(audio_path: str) -> str:
    """使用 ffmpeg 将音频转换为 WAV 格式（解决 M4A 兼容性问题）"""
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


class SenseVoiceTranscriber:
    """SenseVoice 语音识别服务"""

    def __init__(self, api_url: str = None):
        """
        初始化 SenseVoice 识别器

        Args:
            api_url: SenseVoice API 地址
        """
        self.api_url = api_url or os.getenv("SENSEVOICE_API_URL", "http://127.0.0.1:50001/api/v1/asr")
        print(f"🔧 初始化 SenseVoice 识别器: {self.api_url}")

    def process(self, audio_path: str) -> Dict:
        """
        处理音频文件，返回带时间戳的文本

        Returns:
            {
                "file_path": str,
                "language": str,
                "segments": [
                    {"start": float, "end": float, "text": str}
                ]
            }
        """
        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"音频文件不存在: {audio_path}")

        print(f"🎤 识别音频: {audio_path}")

        try:
            # 调用 SenseVoice API
            with open(audio_path, 'rb') as f:
                files = {'files': (audio_path, f, 'audio/wav')}
                response = requests.post(self.api_url, files=files, timeout=300)

            if response.status_code != 200:
                raise Exception(f"API 返回错误: {response.status_code} - {response.text}")

            result = response.json()

            # 解析 SenseVoice 返回结果
            segments = []
            for item in result.get('result', []):
                segments.append({
                    "start": item.get('start', 0),
                    "end": item.get('end', 0),
                    "text": item.get('clean_text', item.get('text', '')).strip()
                })

            output = {
                "file_path": audio_path,
                "language": "zh",
                "segments": segments
            }

            print(f"✅ 识别到 {len(segments)} 个文本片段")

            return output

        except requests.exceptions.Timeout:
            raise Exception("识别超时，请重试")
        except Exception as e:
            raise Exception(f"识别失败: {str(e)}")

    def merge_segments(self, diarization_segments: List[Dict], max_gap: float = 0.5, max_duration: float = 30.0) -> List[Dict]:
        """
        合并相邻的短片段，避免产生太碎的片段

        Args:
            diarization_segments: 原始片段列表
            max_gap: 超过此间隔的两个片段将被合并（秒）
            max_duration: 最大片段长度（秒），避免产生过长片段

        Returns:
            合并后的片段列表
        """
        if not diarization_segments:
            return []

        # 按 start 时间排序
        sorted_segs = sorted(diarization_segments, key=lambda x: x['start'])

        merged = []
        current_start = sorted_segs[0]['start']
        current_end = sorted_segs[0]['end']
        current_speaker = sorted_segs[0]['speaker']

        for seg in sorted_segs[1:]:
            # 计算当前片段时长
            current_duration = current_end - current_start

            # 如果片段间隔小于 max_gap 且不超过最大时长，合并
            if seg['start'] - current_end <= max_gap and current_duration < max_duration:
                current_end = seg['end']
                # 如果说话人相同，更新 speaker
                if seg['speaker'] == current_speaker:
                    current_speaker = seg['speaker']
            else:
                # 保存当前片段
                merged.append({
                    'start': current_start,
                    'end': current_end,
                    'speaker': current_speaker
                })
                current_start = seg['start']
                current_end = seg['end']
                current_speaker = seg['speaker']

        # 保存最后一个片段
        merged.append({
            'start': current_start,
            'end': current_end,
            'speaker': current_speaker
        })

        return merged

    def _extract_audio_segment(self, audio_path: str, start: float, end: float, output_path: str) -> bool:
        """
        使用 ffmpeg 提取音频片段

        Args:
            audio_path: 原始音频路径
            start: 开始时间（秒）
            end: 结束时间（秒）
            output_path: 输出文件路径

        Returns:
            是否成功
        """
        duration = end - start

        # 使用 ffmpeg 提取片段
        # -ss: 开始时间
        # -t: 时长
        # -ar: 采样率 16000
        # -ac: 单声道
        # -vn: 不处理视频（音频文件不需要）
        ffmpeg_bin = get_ffmpeg_bin()
        cmd = [
            ffmpeg_bin, '-y',
            '-i', audio_path,
            '-ss', str(start),
            '-t', str(duration),
            '-ar', '16000',
            '-ac', '1',
            '-vn',
            output_path
        ]

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)

            if result.returncode != 0:
                print(f"   ⚠️ ffmpeg 错误: {result.stderr[:200]}")
                return False

            # 验证输出文件存在且有内容
            if os.path.exists(output_path) and os.path.getsize(output_path) > 0:
                return True
            else:
                print(f"   ⚠️ 输出文件为空或不存在")
                return False

        except Exception as e:
            print(f"   ⚠️ ffmpeg 异常: {e}")
            return False

    def process_segments(self, audio_path: str, diarization_segments: List[Dict], debug: bool = False) -> Dict:
        """
        根据说话人分离的片段，分段识别音频（避免显存溢出）

        Args:
            audio_path: 音频文件路径
            diarization_segments: 说话人分离的片段列表 [{"start": float, "end": float, "speaker": str}, ...]
            debug: 是否保存调试文件（分段后的音频）

        Returns:
            {
                "file_path": str,
                "language": str,
                "segments": [
                    {"start": float, "end": float, "text": str}
                ]
            }
        """
        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"音频文件不存在: {audio_path}")

        print(f"🎤 分段识别音频: {audio_path} ({len(diarization_segments)} 个原始片段)")

        # 预处理：将非 WAV 格式转换为 WAV（解决 M4A 兼容性问题）
        audio_path = convert_audio_to_wav(audio_path)

        # 合并相邻片段
        merged_segments = self.merge_segments(diarization_segments, max_gap=0.5)
        print(f"🔗 合并为 {len(merged_segments)} 个片段")

        all_segments = []
        temp_dir = tempfile.mkdtemp()
        debug_dir = None

        if debug:
            debug_dir = os.path.join(os.path.dirname(audio_path), 'debug_segments')
            os.makedirs(debug_dir, exist_ok=True)

        try:
            for i, dia_seg in enumerate(merged_segments):
                start = dia_seg['start']
                end = dia_seg['end']
                duration = end - start

                # 跳过太短的片段（至少 1 秒）
                if duration < 1.0:
                    print(f"   跳过片段 {i+1}: 时长 {duration:.2f}s < 1s")
                    continue

                # 提取片段音频
                segment_path = os.path.join(temp_dir, f"segment_{i}.wav")

                if not self._extract_audio_segment(audio_path, start, end, segment_path):
                    print(f"   ❌ 片段 {i+1}: [{start:.2f}s - {end:.2f}s] 提取失败")
                    continue

                # 保存调试文件
                if debug_dir:
                    debug_path = os.path.join(debug_dir, f"segment_{i}_{start:.2f}_{end:.2f}.wav")
                    shutil.copy(segment_path, debug_path)

                # 调用 SenseVoice API
                try:
                    with open(segment_path, 'rb') as f:
                        files = {'files': (segment_path, f, 'audio/wav')}
                        response = requests.post(self.api_url, files=files, timeout=60)

                    print(f"   片段 {i+1}: [{start:.2f}s - {end:.2f}s] 响应: {response.status_code}")

                    if response.status_code == 200:
                        result = response.json()
                        text_count = 0
                        for item in result.get('result', []):
                            text = item.get('clean_text', item.get('text', '')).strip()
                            if text:
                                text_count += 1
                                all_segments.append({
                                    "start": start,
                                    "end": end,
                                    "text": text
                                })
                        print(f"   识别到 {text_count} 条文本")
                    else:
                        print(f"   响应内容: {response.text[:200]}")

                except requests.exceptions.Timeout:
                    print(f"   片段 {i+1}: API 超时")
                except Exception as api_err:
                    print(f"   片段 {i+1}: API 错误 - {api_err}")

                # 删除临时文件
                if os.path.exists(segment_path):
                    os.remove(segment_path)

            output = {
                "file_path": audio_path,
                "language": "zh",
                "segments": all_segments
            }

            print(f"✅ 识别到 {len(all_segments)} 个文本片段")

            return output

        except Exception as e:
            raise Exception(f"分段识别失败: {str(e)}")
        finally:
            # 清理临时目录
            if os.path.exists(temp_dir):
                shutil.rmtree(temp_dir)
