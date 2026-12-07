"""
Pydantic 数据模型
"""
from pydantic import BaseModel
from typing import List, Optional
from datetime import date, datetime


class UploadResponse(BaseModel):
    """音频上传响应"""
    status: str
    message: str
    file_id: str
    file_path: str
    converted: Optional[bool] = False
    original_format: Optional[str] = None


class Segment(BaseModel):
    """文本段落"""
    speaker: str
    text: str
    start_time: float
    end_time: float


class DiarizationResult(BaseModel):
    """说话人分离结果"""
    file_id: str
    file_name: str
    total_duration: float
    speakers: List[str]
    segments: List[Segment]
    created_at: datetime
    markdown_content: str


class TaskStatus(BaseModel):
    """任务状态"""
    task_id: str
    status: str  # pending, processing, completed, failed
    progress: int  # 0-100
    message: str


# 数据库任务状态常量
class DbTaskStatus:
    NEW = "new"           # 新建（收到音频文件）
    RECOGNIZING = "recognizing"      # 识别中（提交语音识别）
    RECOGNIZED = "recognized"        # 已识别（获得语音文本）
    GENERATING = "generating"        # 生成中（提交会议纪要接口）
    COMPLETED = "completed"          # 已完成（获得会议纪要）
    FAILED = "failed"
    INVALID = "invalid"


class MeetingSummaryRequest(BaseModel):
    """更新会议纪要请求"""
    meeting_summary: str


class DashboardTaskItem(BaseModel):
    """Dashboard 基础任务项"""
    task_id: str
    title: str
    status: str
    description: Optional[str] = None
    created_date: date
    updated_date: date
    scheduled_date: Optional[date] = None
    finished_date: Optional[date] = None


class DashboardTasksResponse(BaseModel):
    """Dashboard 基础任务列表响应"""
    items: List[DashboardTaskItem]


class ErrorResponse(BaseModel):
    """错误响应"""
    error: str
    detail: Optional[str] = None
