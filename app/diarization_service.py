"""
独立部署的说话人分离模型服务。
"""
import gc
import os
import tempfile
from pathlib import Path
from typing import Dict, Optional

import torch
from fastapi import FastAPI, File, Form, HTTPException, UploadFile

from app.services.diarization_models import (
    CamPlusPlusDiarizationModel,
    SpeakerDiarizationModel,
)


app = FastAPI(
    title="SimpleDot Meeting Assistant Model Service",
    description="独立部署的说话人分离推理服务",
    version="1.0.0",
)

_model_cache: Dict[str, object] = {}


def get_model(model_type: str):
    if model_type not in _model_cache:
        if model_type == "campplus":
            _model_cache[model_type] = CamPlusPlusDiarizationModel()
        elif model_type == "speechbrain":
            _model_cache[model_type] = SpeakerDiarizationModel()
        else:
            raise ValueError(f"不支持的模型类型: {model_type}")
    return _model_cache[model_type]


@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "simpledot-meeting-assistant-model",
        "device": "cuda" if os.getenv("CUDA_VISIBLE_DEVICES") else "cpu",
        "loaded_models": sorted(_model_cache.keys()),
    }


@app.post("/api/v1/diarize")
async def diarize_audio(
    file: UploadFile = File(...),
    model_type: str = Form("speechbrain"),
    num_speakers: Optional[int] = Form(None),
    min_speakers: int = Form(1),
    max_speakers: int = Form(6),
):
    if model_type not in {"speechbrain", "campplus"}:
        raise HTTPException(status_code=400, detail="不支持的模型类型，可选值: speechbrain, campplus")

    suffix = Path(file.filename or "upload.wav").suffix or ".wav"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
        temp_path = temp_file.name
        content = await file.read()
        temp_file.write(content)

    try:
        model = get_model(model_type)
        return model.process(
            temp_path,
            num_speakers=num_speakers,
            min_speakers=min_speakers,
            max_speakers=max_speakers,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"说话人分离失败: {exc}") from exc
    finally:
        # 释放显存，防止长时间运行导致 OOM
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        if os.path.exists(temp_path):
            os.remove(temp_path)
