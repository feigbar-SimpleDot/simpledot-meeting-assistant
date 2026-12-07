"""
API 路由定义
"""
import os
import uuid
import aiofiles
import asyncio
import time
import gc
import subprocess
from datetime import date, datetime
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from typing import Dict, Optional
from pydantic import BaseModel

from app.api.schemas import (
    UploadResponse,
    DiarizationResult,
    DbTaskStatus,
    MeetingSummaryRequest,
    DashboardTaskItem,
    DashboardTasksResponse,
)
from app.database import (
    create_task, get_task, update_task_status, update_task_transcript,
    update_task_meeting_summary, get_task_logs, get_all_tasks, delete_task,
    update_task_status_with_heartbeat, get_task_extra,
    TaskStatus as DbTaskStatusConst, LogLevel
)
from app.services.diarization import DiarizationServiceClient
from app.services.sensevoice import SenseVoiceTranscriber
from app.services.merger import ResultMerger
from app.utils.ffmpeg_utils import (
    SUPPORTED_AUDIO_FORMATS, VIDEO_FORMATS, AUDIO_FORMATS,
    is_supported_format, needs_conversion
)

router = APIRouter()

# 从 app 模块导入统一的应用目录路径
from app import APP_DIR, AUDIO_DIR, OUTPUT_DIR

# 初始化服务
diarization_service = DiarizationServiceClient()
transcriber_service = SenseVoiceTranscriber()


def cleanup_gpu_memory():
    """清理 GPU 显存"""
    try:
        import torch
    except ImportError:
        return

    if torch.cuda.is_available():
        # 同步 CUDA 设备
        torch.cuda.synchronize()
        # 清空缓存
        torch.cuda.empty_cache()
        # 强制垃圾回收
        gc.collect()
        print("🧹 已清理 GPU 显存")


class TaskStatus(BaseModel):
    file_id: str
    status: str
    message: str
    num_speakers: Optional[int] = None
    meeting_overview: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None


DASHBOARD_STATUS_MAPPING = {
    DbTaskStatusConst.NEW: "pending",
    DbTaskStatusConst.RECOGNIZING: "running",
    DbTaskStatusConst.RECOGNIZED: "running",
    DbTaskStatusConst.GENERATING: "running",
    DbTaskStatusConst.COMPLETED: "completed",
    DbTaskStatusConst.FAILED: "failed",
    DbTaskStatusConst.INVALID: "cancelled",
}


def _parse_iso_datetime(value: Optional[str], field_name: str) -> Optional[datetime]:
    """解析数据库中的 ISO 时间字段。"""
    if not value:
        return None

    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=f"任务时间字段无效: {field_name}") from exc


def _to_local_date(value: Optional[datetime]) -> Optional[date]:
    """将任务时间转换为本地日期字段。"""
    if value is None:
        return None
    return value.date()


def _build_dashboard_task_item(task: Dict) -> DashboardTaskItem:
    """将任务记录转换为 dashboard 返回结构。"""
    extra = get_task_extra(task["file_id"]) or {}

    created_at = _parse_iso_datetime(task.get("created_at"), "created_at")
    updated_at = _parse_iso_datetime(task.get("updated_at"), "updated_at")

    finished_at = updated_at if task.get("status") in {
        DbTaskStatusConst.COMPLETED,
        DbTaskStatusConst.FAILED,
        DbTaskStatusConst.INVALID,
    } else None

    title = extra.get("meeting_overview") or task["file_id"]
    description = extra.get("meeting_overview") or "自动生成会议纪要"

    metadata = task.get("metadata")
    if metadata:
        import json
        try:
            parsed_metadata = json.loads(metadata)
            title = parsed_metadata.get("original_filename") or title
        except (TypeError, json.JSONDecodeError):
            pass

    return DashboardTaskItem(
        task_id=task["file_id"],
        title=title,
        status=DASHBOARD_STATUS_MAPPING.get(task["status"], "pending"),
        description=description,
        created_date=_to_local_date(created_at),
        updated_date=_to_local_date(updated_at),
        scheduled_date=None,
        finished_date=_to_local_date(finished_at),
    )


@router.post("/upload", response_model=UploadResponse)
async def upload_audio(
    file: UploadFile = File(...),
    num_speakers: Optional[int] = Form(None, description="指定说话人数量（可选）"),
    meeting_overview: Optional[str] = Form(None, description="会议概述（可选）"),
    model_type: str = Form("speechbrain", description="识别模型类型")
):
    """上传音频文件并创建任务，转码在后台处理阶段执行。"""
    # 获取文件扩展名
    file_ext = os.path.splitext(file.filename)[1].lower()
    all_supported = SUPPORTED_AUDIO_FORMATS | VIDEO_FORMATS | AUDIO_FORMATS
    
    # 验证是否是音频/视频文件
    if not (file_ext in all_supported or file_ext == ''):
        raise HTTPException(
            status_code=400,
            detail={
                "error": "unsupported_format",
                "message": f"不支持的文件格式: {file_ext}。",
                "supported_formats": sorted(all_supported),
                "hint": "系统将自动转换视频格式和其他音频格式为支持的格式"
            }
        )
    
    # 生成唯一文件 ID
    file_id = str(uuid.uuid4())

    # 在数据库中创建任务（包含辅助信息）
    create_task(
        file_id,
        {
            "original_filename": file.filename,
            "file_ext": file_ext,
            "model_type": model_type,
        },
        num_speakers,
        meeting_overview,
    )

    file_name = f"{file_id}{file_ext or '.wav'}"
    file_path = AUDIO_DIR / file_name

    try:
        async with aiofiles.open(file_path, 'wb') as f:
            content = await file.read()
            await f.write(content)

        from app.scheduler import enqueue_recognize
        enqueue_recognize(file_id, file_id, num_speakers, model_type)

        message = "文件上传成功，已自动加入处理队列"
        converted = False
        original_format = None
        if file_ext in VIDEO_FORMATS or file_ext in AUDIO_FORMATS:
            message = f"文件上传成功，将在后台自动转换（{file_ext} → WAV）"
            original_format = file_ext

        return UploadResponse(
            status="success",
            message=message,
            file_id=file_id,
            file_path=str(file_path),
            converted=converted,
            original_format=original_format
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"保存文件失败: {str(e)}")
    
    # 其他情况
    raise HTTPException(
        status_code=400,
        detail={
            "error": "unsupported_format",
            "message": f"不支持的文件格式: {file_ext}",
            "supported_formats": sorted(all_supported)
        }
    )


async def run_process_task(file_id: str, original_file_id: str, num_speakers: Optional[int] = None, model_type: str = "speechbrain"):
    """后台处理任务

    Args:
        file_id: 文件ID（既是文件ID也是任务ID）
        original_file_id: 原始文件ID
        num_speakers: 指定说话人数量（可选）
        model_type: 模型类型 ("speechbrain" 或 "campplus")
    """
    # 更新任务状态为识别中
    update_task_status(file_id, DbTaskStatusConst.RECOGNIZING)

    try:
        # 查找文件
        file_path = None

        for ext in ['.wav', '.mp3', '.m4a', '.flac', '.ogg', '.webm']:
            path = AUDIO_DIR / f"{file_id}{ext}"
            if path.exists():
                file_path = path
                break

        if not file_path:
            raise FileNotFoundError(f"文件不存在: {file_id}")

        print(f"🎯 通过独立说话人分离服务处理: {file_path} ({model_type})")
        
        # 步骤 1: 说话人分离
        if num_speakers:
            print(f"   指定说话人数量: {num_speakers}")
            diarization_result = diarization_service.process(
                str(file_path), 
                num_speakers=num_speakers,
                min_speakers=1,
                max_speakers=max(2, num_speakers),
                model_type=model_type,
            )
        else:
            diarization_result = diarization_service.process(
                str(file_path),
                model_type=model_type,
            )
        
        # 步骤 1.5: 合并相邻片段，避免太碎的片段
        print(f"🔗 合并相邻片段...")
        merged_segments = transcriber_service.merge_segments(
            diarization_result['segments'],
            max_gap=0.5,  # 间隔小于0.5秒的片段合并
            max_duration=30.0  # 最多30秒
        )
        print(f"   原始 {len(diarization_result['segments'])} 个 → 合并后 {len(merged_segments)} 个")
        
        # 步骤 1.9: 释放说话人分离模型的显存
        cleanup_gpu_memory()
        
        # 步骤 2: 语音识别（SenseVoice，分段处理避免显存溢出）
        print(f"🎤 开始语音识别: {file_path}")
        transcription_result = transcriber_service.process_segments(
            str(file_path),
            merged_segments,
            debug=True  # 保存调试文件到 audio/debug_segments/
        )

        # 更新状态为已识别，并保存语音文本
        update_task_status(file_id, DbTaskStatusConst.RECOGNIZED)

        # 步骤 3: 合并结果
        print(f"🔗 合并结果...")
        merger = ResultMerger()
        final_result = merger.merge(diarization_result, transcription_result, file_id, f"{file_id}.wav")
        
        # 保存 markdown 文件
        markdown_path = OUTPUT_DIR / f"{file_id}.md"
        with open(markdown_path, 'w', encoding='utf-8') as f:
            f.write(final_result.markdown_content)

        # 保存语音文本到数据库
        transcript_data = {
            "speakers": final_result.speakers,
            "total_duration": final_result.total_duration,
            "segments": [
                {
                    "speaker": seg.speaker,
                    "text": seg.text,
                    "start_time": seg.start_time,
                    "end_time": seg.end_time
                }
                for seg in final_result.segments
            ]
        }
        update_task_transcript(file_id, transcript_data)

        # 更新任务状态为生成中（等待会议纪要生成）
        update_task_status(file_id, DbTaskStatusConst.GENERATING)

        print(f"✅ 处理完成: {markdown_path}")

    except Exception as e:
        error_msg = str(e)
        print(f"❌ 处理失败: {error_msg}")
        update_task_status(file_id, "failed")


@router.post("/process/{file_id}", response_model=TaskStatus)
async def process_audio(
    file_id: str, 
    num_speakers: Optional[int] = Query(None, ge=1, le=10, description="指定说话人数量（可选，如果不指定则自动检测）"),
    min_duration: float = Query(0.5, ge=0.1, le=5.0, description="最小语音片段时长（秒）"),
    model_type: str = Query("speechbrain", description="说话人分离模型类型（speechbrain 或 campplus）")
):
    """
    处理音频文件（异步）
    
    - **file_id**: 文件ID（从 /api/v1/upload 返回）
    - **num_speakers**: 指定说话人数量（可选）
    - **min_duration**: 最小语音片段时长（秒）
    - **model_type**: 说话人分离模型类型（speechbrain 或 campplus，默认 speechbrain）
    
    返回 file_id，客户端可以轮询 /api/v1/task/{file_id} 查看状态
    """
    # 验证模型类型
    if model_type not in ["speechbrain", "campplus"]:
        raise HTTPException(
            status_code=400, 
            detail="不支持的模型类型，可选值: speechbrain, campplus"
        )
    
    # 查找文件
    file_path = None

    for ext in ['.wav', '.mp3', '.m4a', '.flac', '.ogg', '.webm']:
        path = AUDIO_DIR / f"{file_id}{ext}"
        if path.exists():
            file_path = path
            break

    if not file_path:
        raise HTTPException(status_code=404, detail="文件不存在或已过期")

    task = get_task(file_id)
    if task and task.get("status") == DbTaskStatusConst.INVALID:
        raise HTTPException(status_code=400, detail="无效任务不可重新开始")

    # 加入识别队列（由调度器自动执行）
    from app.scheduler import enqueue_recognize
    enqueue_recognize(file_id, file_id, num_speakers, model_type)

    # 获取任务创建时间
    created_at = task['created_at'] if task else datetime.now().isoformat()

    return TaskStatus(
        file_id=file_id,
        status='recognizing',
        message=f'任务已创建，使用 {model_type} 模型处理',
        created_at=created_at
    )


@router.post("/task/{file_id}/retry")
async def retry_task(file_id: str):
    """手动重试失败的任务（仅对 failed 状态有效）"""
    task = get_task(file_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    if task["status"] == DbTaskStatusConst.INVALID:
        raise HTTPException(status_code=400, detail="无效任务不可重试")

    if task["status"] != DbTaskStatusConst.FAILED:
        raise HTTPException(status_code=400, detail=f"只能重试失败任务，当前状态: {task['status']}")

    extra = get_task_extra(file_id)

    # 根据是否有识别结果决定下一步
    if task.get("transcript") or task.get("meeting_summary"):
        # 重新生成纪要
        update_task_status_with_heartbeat(file_id, DbTaskStatusConst.RECOGNIZED)
        from app.scheduler import enqueue_generate
        enqueue_generate(file_id, file_id)
        return {"message": "已重新提交纪要生成", "file_id": file_id}
    else:
        # 重新识别
        update_task_status_with_heartbeat(file_id, DbTaskStatusConst.NEW)
        from app.scheduler import enqueue_recognize
        num_speakers = extra.get("num_speakers") if extra else None
        metadata = task.get("metadata")
        model_type = "speechbrain"
        if metadata:
            import json
            try:
                model_type = json.loads(metadata).get("model_type", "speechbrain")
            except (TypeError, json.JSONDecodeError):
                model_type = "speechbrain"
        enqueue_recognize(file_id, file_id, num_speakers, model_type)
        return {"message": "已重新提交识别", "file_id": file_id}


@router.get("/task/{file_id}", response_model=TaskStatus)
async def get_task_status(file_id: str):
    """查询任务状态"""
    task = get_task(file_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    extra = get_task_extra(file_id)
    return TaskStatus(
        file_id=file_id,
        status=task['status'],
        message=task.get('message', ''),
        created_at=task['created_at'],
        completed_at=task.get('updated_at'),
        num_speakers=extra.get("num_speakers") if extra else None,
        meeting_overview=extra.get("meeting_overview") if extra else None
    )


@router.get("/task/{file_id}/result")
async def get_task_result(file_id: str):
    """获取任务处理结果"""
    task = get_task(file_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    if task['status'] != DbTaskStatusConst.COMPLETED:
        raise HTTPException(
            status_code=400,
            detail=f"任务未完成，当前状态: {task['status']}"
        )

    # 从数据库获取语音文本
    transcript = task.get('transcript')
    if transcript:
        import json
        return json.loads(transcript)

    return {"message": "无结果"}


@router.get("/result/{file_id}")
async def get_result(file_id: str):
    """获取处理结果（Markdown 文件）"""
    markdown_path = OUTPUT_DIR / f"{file_id}.md"

    if not markdown_path.exists():
        raise HTTPException(status_code=404, detail="结果文件不存在")

    return FileResponse(
        path=str(markdown_path),
        filename=f"{file_id}_result.md",
        media_type="text/markdown"
    )


@router.get("/result/{file_id}/json")
async def get_result_json(file_id: str):
    """获取处理结果（JSON 格式，用于 Web 界面展示）"""
    markdown_path = OUTPUT_DIR / f"{file_id}.md"

    if not markdown_path.exists():
        raise HTTPException(status_code=404, detail="结果文件不存在")

    # 读取 Markdown 文件，解析元信息
    try:
        with open(markdown_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # 解析 Markdown
        result = parse_markdown_result(content, file_id, markdown_path)
        return JSONResponse(result)

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"解析结果失败: {str(e)}")


def parse_markdown_result(content: str, file_id: str, markdown_path: Path) -> Dict:
    """解析 Markdown 结果文件"""
    import re

    result = {
        "file_id": file_id,
        "file_name": f"{file_id}.wav",
        "created_at": datetime.fromtimestamp(markdown_path.stat().st_ctime).isoformat(),
        "duration": "未知",
        "speakers": [],
        "segments": []
    }

    # 解析元信息
    duration_match = re.search(r'\*\*总时长\*\*:\s*(.+)', content)
    if duration_match:
        result["duration"] = duration_match.group(1).strip()

    speakers_match = re.search(r'\*\*说话人\*\*:\s*(.+)', content)
    if speakers_match:
        result["speakers"] = [s.strip() for s in speakers_match.group(1).split(',')]

    # 解析对话内容
    # 格式: **SPEAKER_XX** `[00:00:00 → 00:00:15]`
    pattern = r'\*\*([^\*]+?)\*\*\s*`\[([^\]]+)\]`\s*\n(.+?)(?=\n\*\*|\n---|\Z)'
    matches = re.findall(pattern, content, re.DOTALL)

    for speaker, timestamp, text in matches:
        times = timestamp.split(' → ')
        result["segments"].append({
            "speaker": speaker.strip(),
            "start": parse_timestamp(times[0]),
            "end": parse_timestamp(times[1]) if len(times) > 1 else 0,
            "text": text.strip().replace('\n', ' ')
        })

    return result


def parse_timestamp(ts: str) -> float:
    """解析时间戳字符串为秒数"""
    import re
    match = re.match(r'(\d{2}):(\d{2}):(\d{2})', ts)
    if match:
        h, m, s = match.groups()
        return int(h) * 3600 + int(m) * 60 + int(s)
    return 0


@router.get("/files")
async def list_files():
    """列出所有任务（从数据库获取）"""
    from app.scheduler import get_queue_status
    tasks = get_all_tasks()
    files = []
    for task in tasks:
        extra = get_task_extra(task['file_id'])
        files.append({
            "file_id": task['file_id'],
            "status": task['status'],
            "created_at": task['created_at'],
            "updated_at": task['updated_at'],
            "num_speakers": extra.get("num_speakers") if extra else None,
            "meeting_overview": extra.get("meeting_overview") if extra else None,
            "last_heartbeat_at": task.get("last_heartbeat_at")
        })
    return {"files": files, "queue_status": get_queue_status()}


@router.get("/dashboard/tasks", response_model=DashboardTasksResponse)
async def get_dashboard_tasks(
    start_date: date = Query(..., description="统计起始日期，格式 YYYY-MM-DD"),
    end_date: date = Query(..., description="统计结束日期，格式 YYYY-MM-DD"),
    status: Optional[str] = Query(None, description="按统一状态过滤"),
):
    """返回 dashboard 所需的基础任务数据，不分页。"""
    if start_date > end_date:
        raise HTTPException(status_code=400, detail="start_date 不能晚于 end_date")

    if status and status not in {"pending", "running", "completed", "failed", "cancelled"}:
        raise HTTPException(status_code=400, detail="status 仅支持 pending、running、completed、failed、cancelled")

    items = []
    for task in get_all_tasks():
        item = _build_dashboard_task_item(task)
        if start_date <= item.created_date <= end_date:
            items.append(item)

    if status:
        items = [item for item in items if item.status == status]

    return DashboardTasksResponse(items=items)


@router.delete("/files/{file_id}")
async def delete_result(file_id: str):
    """删除处理结果（包括数据库记录和文件）"""
    # 删除数据库记录
    task_deleted = delete_task(file_id)

    # 删除文件
    deleted = []
    for ext in ['.md', '.txt', '.rttm']:
        path = OUTPUT_DIR / f"{file_id}{ext}"
        if path.exists():
            path.unlink()
            deleted.append(str(path))

    # 删除原始音频
    for ext in ['.wav', '.mp3', '.m4a', '.flac', '.ogg', '.webm']:
        path = AUDIO_DIR / f"{file_id}{ext}"
        if path.exists():
            path.unlink()
            deleted.append(str(path))

    if not task_deleted and not deleted:
        raise HTTPException(status_code=404, detail="任务不存在")

    return {"message": f"已删除任务及 {len(deleted)} 个文件"}


@router.get("/task/{file_id}/meeting-summary")
async def get_meeting_summary(file_id: str):
    """获取会议纪要"""
    task = get_task(file_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    summary = task.get('meeting_summary')
    if not summary:
        raise HTTPException(status_code=404, detail="暂无会议纪要")

    return {"file_id": file_id, "meeting_summary": summary}


@router.post("/task/{file_id}/meeting-summary")
async def update_meeting_summary(file_id: str, request: MeetingSummaryRequest):
    """更新会议纪要"""
    task = get_task(file_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    # 更新会议纪要
    update_task_meeting_summary(file_id, request.meeting_summary)

    return {"message": "会议纪要已更新", "file_id": file_id}


@router.get("/task/{file_id}/logs")
async def get_task_log(file_id: str):
    """获取任务日志"""
    task = get_task(file_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    logs = get_task_logs(file_id)
    return {"logs": logs}
