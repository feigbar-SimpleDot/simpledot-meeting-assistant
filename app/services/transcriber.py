"""
远端转写客户端示例。

当前生产链路主要使用 `app/services/sensevoice.py`，本模块保留旧路径，
统一改为通过 HTTP 调用独立转写服务。
"""
import os
from typing import Dict, Optional

import requests


class WhisperTranscriber:
    """兼容旧调用名的远端转写客户端。"""

    def __init__(self, api_url: Optional[str] = None):
        self.api_url = api_url or os.getenv(
            "WHISPER_API_URL",
            os.getenv("SENSEVOICE_API_URL", "http://127.0.0.1:50001/api/v1/asr"),
        )
        print(f"🔧 初始化转写客户端: {self.api_url}")

    def process(self, audio_path: str) -> Dict:
        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"音频文件不存在: {audio_path}")

        print(f"🎤 调用远端转写服务: {audio_path}")

        try:
            with open(audio_path, "rb") as audio_file:
                files = {"files": (os.path.basename(audio_path), audio_file, "audio/wav")}
                response = requests.post(self.api_url, files=files, timeout=300)

            if response.status_code != 200:
                raise RuntimeError(f"转写服务返回错误: {response.status_code} - {response.text[:300]}")

            result = response.json()
            segments = []
            for item in result.get("result", []):
                segments.append(
                    {
                        "start": round(item.get("start", 0), 3),
                        "end": round(item.get("end", 0), 3),
                        "text": item.get("clean_text", item.get("text", "")).strip(),
                    }
                )

            output = {
                "file_path": audio_path,
                "language": result.get("language", "zh"),
                "segments": segments,
            }
            print(f"✅ 识别到 {len(segments)} 个文本片段")
            return output
        except requests.exceptions.Timeout as exc:
            raise RuntimeError("转写服务请求超时") from exc
        except requests.RequestException as exc:
            raise RuntimeError(f"转写服务不可用: {exc}") from exc
