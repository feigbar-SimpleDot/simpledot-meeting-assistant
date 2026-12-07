# Project Brief

## Overview
多人语音分离与识别服务，基于 **SpeechBrain ECAPA-TDNN** + **SenseVoice**，自动识别会议录音中的不同说话人并生成带时间戳的 Markdown 记录。

## Core Requirements
- ✅ 说话人分离（SpeechBrain ECAPA-TDNN，多语言支持）
- ✅ 语音识别（SenseVoice，中文高精度）
- ✅ 异步处理大文件
- ✅ Markdown 输出（带时间戳和说话人标签）
- ✅ Docker 部署，GPU 加速

## Goals
- 提供高准确率的说话人分离服务
- 支持中文会议场景
- 一键部署，易于使用

## Success Criteria
- 成功识别不同说话人
- 语音识别准确率满足中文会议需求
- 处理过程稳定，无崩溃
