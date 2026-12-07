"""
任务调度器 - 队列管理和心跳监控
"""
import asyncio
import json
import threading
import time
import queue
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Dict, Any

from app.database import (
    get_task, get_pending_tasks, get_task_extra,
    update_task_status_with_heartbeat, mark_task_failed, mark_task_invalid, add_log,
    update_task_transcript,
    update_heartbeat, TaskStatus, LogLevel
)
from app import AUDIO_DIR, OUTPUT_DIR
from app.meeting_agent import generate_meeting_summary
from app.utils.ffmpeg_utils import needs_conversion, convert_audio


def _is_effectively_empty_transcript(markdown_content: str, segments: list[dict]) -> bool:
    """过滤只有空白或无文本的识别结果。"""
    if any((seg.get("text") or "").strip() for seg in segments):
        return False
    return not markdown_content.strip()


def _resolve_task_audio_path(file_id: str) -> Optional[Path]:
    """查找任务当前音频文件，兼容上传后待转码的原始格式。"""
    for path in sorted(AUDIO_DIR.glob(f"{file_id}*")):
        if path.is_file():
            return path
    return None


def _prepare_audio_for_recognition(file_id: str, file_path: Path) -> Path:
    """在进入识别前完成必要的转码。"""
    if not needs_conversion(str(file_path)):
        return file_path

    converted_path = AUDIO_DIR / f"{file_id}.wav"
    success, error_msg = convert_audio(str(file_path), str(converted_path))
    if not success:
        raise RuntimeError(f"音频转换失败: {error_msg}")

    if file_path != converted_path and file_path.exists():
        try:
            file_path.unlink()
        except OSError:
            pass

    return converted_path


# ============ 队列状态 ============
# `queue.Queue` supports cross-thread producers. The API handlers run in the
# FastAPI thread, while the workers consume in the dedicated scheduler thread.
_recognize_queue: queue.Queue = queue.Queue()
_generate_queue: queue.Queue = queue.Queue()
_recognize_running: bool = False
_generate_running: bool = False
_heartbeat_interval: int = 30  # 心跳间隔（秒）
_stall_threshold: int = 600  # 10分钟无更新视为停滞


def _get_task_model_type(task: Dict[str, Any]) -> str:
    """从任务元数据中恢复识别模型类型。"""
    metadata = task.get("metadata")
    if not metadata:
        return "speechbrain"

    try:
        parsed = json.loads(metadata) if isinstance(metadata, str) else metadata
    except json.JSONDecodeError:
        return "speechbrain"

    return parsed.get("model_type", "speechbrain")


# ============ 识别任务 ============
async def _do_recognize_task(file_id: str, original_file_id: str, num_speakers: Optional[int], model_type: str) -> None:
    """执行识别任务（内部）"""
    from app.services.diarization import DiarizationServiceClient
    from app.services.sensevoice import SenseVoiceTranscriber
    from app.services.merger import ResultMerger
    import gc

    try:
        import torch
    except ImportError:
        torch = None

    add_log(file_id, LogLevel.INFO, f"识别任务开始执行，模型: {model_type}")

    # 查找文件
    file_path = _resolve_task_audio_path(file_id)

    if not file_path:
        mark_task_failed(file_id, "音频文件不存在")
        return

    try:
        file_path = _prepare_audio_for_recognition(file_id, file_path)
        add_log(file_id, LogLevel.INFO, f"识别输入文件: {file_path.name}")

        diarization_service = DiarizationServiceClient()
        transcriber_service = SenseVoiceTranscriber()

        # 说话人分离
        add_log(file_id, LogLevel.INFO, "开始说话人分离...")
        update_heartbeat(file_id)
        diarization_result = await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: diarization_service.process(
                str(file_path),
                num_speakers=num_speakers,
                min_speakers=1,
                max_speakers=max(2, num_speakers) if num_speakers else 6,
                model_type=model_type,
            ),
        )
        update_heartbeat(file_id)

        add_log(file_id, LogLevel.INFO, f"说话人分离完成，检测到 {len(diarization_result.get('speakers', []))} 位说话人")

        diarization_segments = diarization_result.get("segments", [])
        if not diarization_segments:
            mark_task_invalid(file_id, "说话人分离结果为空，未识别到有效语音")
            return

        merged_segments = transcriber_service.merge_segments(
            diarization_segments,
            max_gap=0.5,
            max_duration=30.0,
        )

        if not merged_segments:
            mark_task_invalid(file_id, "未生成可识别的语音片段，任务终止")
            return

        # 语音识别
        add_log(file_id, LogLevel.INFO, "开始语音识别...")
        transcriber_result = await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: transcriber_service.process_segments(
                str(file_path),
                merged_segments,
                debug=True,
            ),
        )
        update_heartbeat(file_id)

        # 合并结果
        add_log(file_id, LogLevel.INFO, "合并识别结果...")
        merger = ResultMerger()
        merged = merger.merge(diarization_result, transcriber_result, file_id, f"{file_id}.wav")
        update_heartbeat(file_id)

        markdown_path = OUTPUT_DIR / f"{file_id}.md"
        with open(markdown_path, "w", encoding="utf-8") as file_obj:
            file_obj.write(merged.markdown_content)

        transcript_data = {
            "speakers": merged.speakers,
            "total_duration": merged.total_duration,
            "segments": [
                {
                    "speaker": seg.speaker,
                    "text": seg.text,
                    "start_time": seg.start_time,
                    "end_time": seg.end_time,
                }
                for seg in merged.segments
            ],
            "markdown_content": merged.markdown_content,
        }

        if _is_effectively_empty_transcript(merged.markdown_content, transcript_data["segments"]):
            mark_task_invalid(file_id, "语音识别结果为空，未识别到有效语音")
            return

        update_task_transcript(file_id, transcript_data)

        # 更新为已识别状态
        update_task_status_with_heartbeat(file_id, TaskStatus.RECOGNIZED)
        add_log(file_id, LogLevel.INFO, f"识别完成，共 {len(merged.segments)} 个片段")

        # 自动入纪要队列
        add_log(file_id, LogLevel.INFO, "自动提交生成会议纪要...")
        enqueue_generate(file_id, original_file_id)

    except Exception as e:
        import traceback
        mark_task_failed(file_id, str(e))
        add_log(file_id, LogLevel.ERROR, f"识别异常: {traceback.format_exc()}")
    finally:
        global _recognize_running
        _recognize_running = False
        gc.collect()
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()


async def _recognize_worker() -> None:
    """识别队列 Worker"""
    global _recognize_running
    while True:
        item = await asyncio.to_thread(_recognize_queue.get)
        _recognize_running = True
        file_id = item["file_id"]
        add_log(file_id, LogLevel.INFO, "开始从队列执行识别任务")
        try:
            await _do_recognize_task(
                file_id,
                item["original_file_id"],
                item.get("num_speakers"),
                item.get("model_type", "speechbrain")
            )
        except Exception as e:
            import traceback
            mark_task_failed(file_id, str(e))
            add_log(file_id, LogLevel.ERROR, f"识别任务异常: {traceback.format_exc()}")
        finally:
            _recognize_queue.task_done()


# ============ 纪要生成任务 ============
async def _do_generate_task(file_id: str, original_file_id: str) -> None:
    """执行纪要生成任务（内部）"""
    add_log(file_id, LogLevel.INFO, "开始生成会议纪要...")

    try:
        # 获取识别结果
        task = get_task(file_id)
        if not task:
            mark_task_failed(file_id, "任务不存在")
            return

        transcript = task.get("transcript")
        if not transcript:
            from app import OUTPUT_DIR
            md_path = OUTPUT_DIR / f"{file_id}.md"
            if md_path.exists():
                with open(md_path, "r", encoding="utf-8") as f:
                    content = f.read()
            else:
                mark_task_failed(file_id, "识别结果不存在，无法生成会议纪要")
                return
        else:
            data = json.loads(transcript)
            content = data.get("markdown_content", "")

        if not content.strip():
            mark_task_invalid(file_id, "识别文本为空，无法生成会议纪要")
            return

        # 获取辅助信息
        extra = get_task_extra(file_id) or {}
        num_speakers = extra.get("num_speakers")
        meeting_overview = extra.get("meeting_overview", "")

        # 构建 markdown 内容
        full_content = f"# 会议记录: {file_id}\n\n"
        if num_speakers:
            full_content += f"**说话人数**: {num_speakers}\n"
        full_content += f"{content}\n"

        add_log(file_id, LogLevel.INFO, "调用本机 OpenClaw 生成会议纪要...")
        update_heartbeat(file_id)
        result = await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: generate_meeting_summary(
                file_id=file_id,
                markdown_content=full_content,
                meeting_overview=meeting_overview,
                num_speakers=num_speakers,
            ),
        )
        update_heartbeat(file_id)

        from app.database import update_task_meeting_summary

        update_task_meeting_summary(file_id, result["meeting_summary"])
        update_heartbeat(file_id)
        add_log(file_id, LogLevel.INFO, f"会议纪要生成完成，已保存到 {result['output_path']}")

    except Exception as e:
        import traceback
        mark_task_failed(file_id, str(e))
        add_log(file_id, LogLevel.ERROR, f"纪要生成异常: {traceback.format_exc()}")
    finally:
        global _generate_running
        _generate_running = False


async def _generate_worker() -> None:
    """纪要队列 Worker"""
    global _generate_running
    while True:
        item = await asyncio.to_thread(_generate_queue.get)
        _generate_running = True
        file_id = item["file_id"]
        add_log(file_id, LogLevel.INFO, "开始从队列执行纪要生成任务")
        try:
            await _do_generate_task(file_id, item.get("original_file_id", file_id))
        except Exception as e:
            import traceback
            mark_task_failed(file_id, str(e))
            add_log(file_id, LogLevel.ERROR, f"纪要生成任务异常: {traceback.format_exc()}")
        finally:
            _generate_queue.task_done()


# ============ 心跳监控（独立线程） ============
def _heartbeat_loop() -> None:
    """心跳检查循环（在独立线程中运行）"""
    import sqlite3
    from app.database import DB_PATH

    while True:
        time.sleep(_heartbeat_interval)
        try:
            conn = sqlite3.connect(str(DB_PATH))
            cursor = conn.cursor()
            threshold = (datetime.now() - timedelta(seconds=_stall_threshold)).isoformat()
            cursor.execute(
                "SELECT file_id, status, last_heartbeat_at, created_at FROM tasks WHERE status IN (?, ?, ?)",
                ("new", "recognizing", "generating")
            )
            rows = cursor.fetchall()
            conn.close()

            for row in rows:
                file_id, status, last_hb, created_at = row
                if status == "new":
                    # new 任务：检查 created_at，超过阈值直接失败
                    if created_at and created_at < threshold:
                        mark_task_failed(file_id, "任务排队超时（10分钟内未被处理）")
                        add_log(file_id, LogLevel.WARNING, "心跳停滞，标记为失败（最后心跳: " + str(last_hb) + "）")
                elif last_hb and last_hb < threshold:
                    # 处理中任务：检查心跳
                    mark_task_failed(file_id, "任务超时无响应（心跳停滞超过10分钟）")
                    add_log(file_id, LogLevel.WARNING, "心跳停滞，标记为失败（最后心跳: " + str(last_hb) + "）")

        except Exception as e:
            print(f"[Heartbeat] 检查异常: {e}")


# ============ 公共接口 ============
def enqueue_recognize(file_id: str, original_file_id: str, num_speakers: Optional[int] = None, model_type: str = "speechbrain") -> None:
    """将识别任务加入队列"""
    update_task_status_with_heartbeat(file_id, TaskStatus.RECOGNIZING)
    _recognize_queue.put_nowait({
        "file_id": file_id,
        "original_file_id": original_file_id,
        "num_speakers": num_speakers,
        "model_type": model_type
    })
    add_log(file_id, LogLevel.INFO, "识别任务已入队列")


def enqueue_generate(file_id: str, original_file_id: Optional[str] = None) -> None:
    """将纪要生成任务加入队列"""
    update_task_status_with_heartbeat(file_id, TaskStatus.GENERATING)
    _generate_queue.put_nowait({
        "file_id": file_id,
        "original_file_id": original_file_id or file_id
    })
    add_log(file_id, LogLevel.INFO, "纪要生成任务已入队列")


def get_queue_status() -> Dict[str, Any]:
    """查询队列状态"""
    return {
        "recognize_running": _recognize_running,
        "recognize_queue_size": _recognize_queue.qsize(),
        "generate_running": _generate_running,
        "generate_queue_size": _generate_queue.qsize(),
    }


def _recover_pending_tasks() -> None:
    """启动时恢复数据库中的遗留任务。"""
    pending_tasks = get_pending_tasks()
    if not pending_tasks:
        return

    for task in pending_tasks:
        file_id = task["file_id"]
        extra = get_task_extra(file_id) or {}
        status = task.get("status")

        if status in (TaskStatus.NEW, TaskStatus.RECOGNIZING):
            enqueue_recognize(
                file_id,
                file_id,
                extra.get("num_speakers"),
                _get_task_model_type(task)
            )
            add_log(file_id, LogLevel.WARNING, "服务启动后检测到遗留识别任务，已重新入队")
        elif status == TaskStatus.GENERATING:
            enqueue_generate(file_id, file_id)
            add_log(file_id, LogLevel.WARNING, "服务启动后检测到遗留纪要任务，已重新入队")


def start_scheduler() -> None:
    """启动调度器（启动 Worker 和心跳线程）"""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    # 启动识别 Worker
    loop.create_task(_recognize_worker())

    # 启动纪要生成 Worker
    loop.create_task(_generate_worker())

    # 恢复遗留任务，避免服务重启后队列丢失
    _recover_pending_tasks()

    # 启动心跳线程
    hb_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
    hb_thread.start()

    print("调度器已启动（识别队列 + 纪要队列 + 心跳监控）")
    loop.run_forever()
