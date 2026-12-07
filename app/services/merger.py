"""
结果合并服务 - 将说话人分离和语音识别结果合并
"""
from typing import Dict, List
from datetime import datetime
from app.api.schemas import DiarizationResult, Segment


class ResultMerger:
    """结果合并器"""
    
    def merge(
        self,
        diarization_result: Dict,
        transcription_result: Dict,
        file_id: str,
        file_name: str
    ) -> DiarizationResult:
        """
        合并说话人分离和语音识别结果
        
        算法：
        1. 对于每个语音识别片段，找到其时间范围内的说话人
        2. 如果没有匹配的说话人，标记为 "UNKNOWN"
        """
        diarization_segments = diarization_result["segments"]
        transcription_segments = transcription_result["segments"]
        
        merged_segments = []
        
        for trans_seg in transcription_segments:
            # 找到覆盖当前文本片段的说话人片段
            speaker = self._find_speaker(
                trans_seg["start"],
                trans_seg["end"],
                diarization_segments
            )
            
            merged_segments.append(Segment(
                speaker=speaker,
                text=trans_seg["text"],
                start_time=trans_seg["start"],
                end_time=trans_seg["end"]
            ))
        
        # 生成 Markdown
        markdown_content = self._generate_markdown(
            file_name,
            diarization_result["duration"],
            diarization_result["speakers"],
            merged_segments
        )
        
        return DiarizationResult(
            file_id=file_id,
            file_name=file_name,
            total_duration=diarization_result["duration"],
            speakers=diarization_result["speakers"],
            segments=merged_segments,
            created_at=datetime.now(),
            markdown_content=markdown_content
        )
    
    def _find_speaker(
        self,
        start: float,
        end: float,
        diarization_segments: List[Dict]
    ) -> str:
        """找到覆盖指定时间范围的说话人"""
        
        for dia_seg in diarization_segments:
            # 检查时间重叠
            if dia_seg["start"] <= start < dia_seg["end"]:
                return dia_seg["speaker"]
            # 处理边界情况（开始时间正好是片段结束）
            if dia_seg["start"] <= end <= dia_seg["end"]:
                return dia_seg["speaker"]
        
        # 如果没有找到完全覆盖的，取重叠最多的
        best_speaker = "UNKNOWN"
        best_overlap = 0
        
        for dia_seg in diarization_segments:
            overlap_start = max(start, dia_seg["start"])
            overlap_end = min(end, dia_seg["end"])
            overlap = max(0, overlap_end - overlap_start)
            
            if overlap > best_overlap:
                best_overlap = overlap
                best_speaker = dia_seg["speaker"]
        
        return best_speaker
    
    def _format_time(self, seconds: float) -> str:
        """格式化时间（秒 -> HH:MM:SS）"""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    
    def _generate_markdown(
        self,
        file_name: str,
        duration: float,
        speakers: List[str],
        segments: List[Segment]
    ) -> str:
        """生成 Markdown 内容"""
        
        md = f"# 会议记录: {file_name}\n\n"
        md += f"**总时长**: {self._format_time(duration)}\n"
        md += f"**说话人数**: {len(speakers)}\n"
        md += f"**说话人**: {', '.join(speakers)}\n"
        md += f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        md += "---\n\n"
        md += "## 对话内容\n\n"
        
        for seg in segments:
            time_range = f"`[{self._format_time(seg.start_time)} → {self._format_time(seg.end_time)}]`"
            md += f"**{seg.speaker}** {time_range}\n\n"
            md += f"{seg.text}\n\n"
            md += "---\n\n"
        
        return md
