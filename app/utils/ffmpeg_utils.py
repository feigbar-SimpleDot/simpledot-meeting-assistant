"""
FFmpeg 音频处理工具
"""
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Tuple


# 原生支持的音频格式（无需转换）
SUPPORTED_AUDIO_FORMATS = {'.wav', '.mp3', '.flac', '.ogg', '.webm'}

# 需要 ffmpeg 转换的格式（包括视频和其他音频）
VIDEO_FORMATS = {'.mp4', '.avi', '.mkv', '.mov', '.flv', '.wmv', '.m4v'}
AUDIO_FORMATS = {'.m4a', '.aac', '.wma', '.aiff', '.aif', '.opus', '.ac3', '.dts'}

# 从 app 模块导入统一的应用目录路径
from app import APP_DIR, AUDIO_DIR


def get_file_extension(filename: str) -> str:
    """获取文件扩展名"""
    return os.path.splitext(filename)[1].lower()


def get_ffmpeg_bin() -> str:
    """获取 ffmpeg 可执行文件路径，优先读取环境变量。"""
    env_candidates = [
        os.getenv('FFMPEG_PATH'),
        os.getenv('FFMPEG_BIN'),
    ]
    for candidate in env_candidates:
        if candidate:
            return candidate

    detected = shutil.which('ffmpeg')
    if detected:
        return detected

    fallback_candidates = [
        '/opt/homebrew/bin/ffmpeg',
        '/usr/local/bin/ffmpeg',
        '/usr/bin/ffmpeg',
    ]
    for candidate in fallback_candidates:
        if os.path.exists(candidate):
            return candidate

    return 'ffmpeg'


def convert_audio(input_path: str, output_path: str) -> Tuple[bool, Optional[str]]:
    """
    使用 ffmpeg 将音频转换为 WAV 格式
    
    Args:
        input_path: 输入文件路径
        output_path: 输出文件路径
    
    Returns:
        (是否成功, 错误信息)
    """
    try:
        ffmpeg_bin = get_ffmpeg_bin()
        cmd = [
            ffmpeg_bin, '-y', '-i', input_path,
            '-acodec', 'pcm_s16le',  # 16-bit PCM
            '-ar', '16000',           # 16kHz 采样率
            '-ac', '1',               # 单声道
            output_path
        ]
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300  # 5分钟超时
        )
        
        if result.returncode != 0:
            error_msg = result.stderr or '未知错误'
            print(f"❌ FFmpeg 转换失败: {error_msg}")
            return False, error_msg
        
        return True, None
        
    except subprocess.TimeoutExpired:
        return False, '转换超时（超过5分钟）'
    except Exception as e:
        return False, str(e)


def is_supported_format(filename: str) -> bool:
    """检查文件是否是目前支持的音频格式"""
    ext = get_file_extension(filename)
    return ext in SUPPORTED_AUDIO_FORMATS


def needs_conversion(filename: str) -> bool:
    """检查文件是否需要转换"""
    ext = get_file_extension(filename)
    # 需要转换的情况：视频格式 或 其他音频格式
    return ext in VIDEO_FORMATS or ext in AUDIO_FORMATS


async def process_uploaded_file(file_path: Path) -> Tuple[Path, str]:
    """
    处理上传的文件，如果需要则转换为支持的格式
    
    Args:
        file_path: 上传的文件路径
    
    Returns:
        (最终文件路径, 原始文件名)
    """
    original_name = file_path.stem
    ext = get_file_extension(str(file_path))
    
    # 如果已经是支持的格式，直接返回
    if is_supported_format(str(file_path)):
        print(f"✅ 文件已是支持格式: {ext}")
        return file_path, original_name
    
    # 需要转换的情况
    if needs_conversion(str(file_path)):
        print(f"🔄 检测到需要转换的格式: {ext}")
        
        # 输出路径
        output_path = AUDIO_DIR / f"{original_name}.wav"
        
        # 调用 ffmpeg 转换
        success, error_msg = convert_audio(str(file_path), str(output_path))
        
        if success:
            print(f"✅ 转换成功: {original_name}{ext} → {original_name}.wav")
            # 删除原始文件
            try:
                file_path.unlink()
            except:
                pass
            return output_path, original_name
        else:
            raise Exception(f"音频转换失败: {error_msg}")
    
    # 不支持的格式
    raise Exception(f"不支持的文件格式: {ext}")
