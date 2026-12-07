"""
说话人分离客户端 - 通过独立模型服务调用
"""
import os
from typing import Dict, Optional

import requests


class DiarizationServiceClient:
    """说话人分离服务客户端。"""

    def __init__(
        self,
        api_url: Optional[str] = None,
        timeout: Optional[float] = None,
    ):
        self.api_url = api_url or os.getenv(
            "DIARIZATION_SERVICE_URL",
            "http://127.0.0.1:8001/api/v1/diarize",
        )
        self.timeout = timeout or float(os.getenv("DIARIZATION_REQUEST_TIMEOUT", "600"))
        print(f"🔧 初始化说话人分离客户端: {self.api_url}")

    def process(
        self,
        audio_path: str,
        num_speakers: Optional[int] = None,
        min_speakers: int = 1,
        max_speakers: int = 6,
        model_type: str = "speechbrain",
    ) -> Dict:
        """上传音频到独立说话人分离服务并返回结果。"""
        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"音频文件不存在: {audio_path}")

        print(f"🎯 调用远端说话人分离服务: {audio_path}")

        data = {
            "model_type": model_type,
            "min_speakers": str(min_speakers),
            "max_speakers": str(max_speakers),
        }
        if num_speakers is not None:
            data["num_speakers"] = str(num_speakers)

        try:
            with open(audio_path, "rb") as audio_file:
                files = {
                    "file": (
                        os.path.basename(audio_path),
                        audio_file,
                        "audio/wav",
                    )
                }
                response = requests.post(
                    self.api_url,
                    files=files,
                    data=data,
                    timeout=self.timeout,
                )

            if response.status_code != 200:
                raise RuntimeError(
                    f"说话人分离服务返回错误: {response.status_code} - {response.text[:300]}"
                )

            result = response.json()
            print(
                "✅ 说话人分离完成: "
                f"{len(result.get('speakers', []))} 位说话人，"
                f"{len(result.get('segments', []))} 个片段"
            )
            return result
        except requests.exceptions.Timeout as exc:
            raise RuntimeError("说话人分离服务请求超时") from exc
        except requests.RequestException as exc:
            raise RuntimeError(f"说话人分离服务不可用: {exc}") from exc


# 向后兼容旧调用名。
SpeakerDiarization = DiarizationServiceClient
