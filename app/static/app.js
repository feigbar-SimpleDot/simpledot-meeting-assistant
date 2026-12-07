
        const API_BASE = '/api/v1';
        let currentFileId = null;
        let currentTaskId = null;
        let pollingTimer = null;

        function escapeHtml(value) {
            return String(value ?? '')
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        }

        function getLogClass(level) {
            switch ((level || '').toUpperCase()) {
                case 'ERROR':
                    return 'error';
                case 'WARNING':
                    return 'warning';
                case 'INFO':
                default:
                    return 'info';
            }
        }

        // 初始化
        document.addEventListener('DOMContentLoaded', () => {
            initUpload();
            loadTasks();
        });

        // 上传功能
        function initUpload() {
            const zone = document.getElementById('uploadZone');
            const input = document.getElementById('fileInput');

            zone.addEventListener('click', () => input.click());

            zone.addEventListener('dragover', (e) => {
                e.preventDefault();
                zone.classList.add('dragover');
            });

            zone.addEventListener('dragleave', () => {
                zone.classList.remove('dragover');
            });

            zone.addEventListener('drop', (e) => {
                e.preventDefault();
                zone.classList.remove('dragover');
                const files = e.dataTransfer.files;
                if (files.length > 0) {
                    uploadFile(files[0]);
                }
            });

            input.addEventListener('change', () => {
                if (input.files.length > 0) {
                    uploadFile(input.files[0]);
                }
            });
        }

        // 上传文件
        async function uploadFile(file) {
            const formData = new FormData();
            formData.append('file', file);
            // 添加额外参数
            const numSp = document.getElementById('numSpeakers').value;
            const meetOv = document.getElementById('meetingOverviewUpload').value;
            if (numSp) formData.append('num_speakers', numSp);
            if (meetOv) formData.append('meeting_overview', meetOv);
            formData.append('model_type', document.getElementById('modelType').value);

            const progressContainer = document.getElementById('uploadProgress');
            const progressFill = document.getElementById('uploadProgressFill');
            const progressText = document.getElementById('uploadProgressText');

            progressContainer.classList.add('active');
            progressFill.style.width = '0%';
            progressText.textContent = `正在上传: ${file.name}`;

            try {
                const xhr = new XMLHttpRequest();
                
                xhr.upload.onprogress = (e) => {
                    if (e.lengthComputable) {
                        const percent = Math.round((e.loaded / e.total) * 100);
                        progressFill.style.width = percent + '%';
                        progressText.textContent = `上传中: ${percent}%`;
                    }
                };

                xhr.onload = async () => {
                    if (xhr.status !== 200) {
                        // 尝试解析错误信息
                        try {
                            const errorData = JSON.parse(xhr.responseText);
                            const errorMsg = errorData.detail?.message || errorData.detail || errorData.error || xhr.statusText;
                            const supportedFormats = errorData.detail?.supported_formats?.join(', ') || 'wav, mp3, flac, ogg, webm, mp4, avi, m4a, aac';
                            
                            // 显示详细错误
                            showToast(`上传失败: ${errorMsg}`, 'error');
                            addLog('error', `❌ 上传失败: ${errorMsg}`);
                            
                            if (errorData.detail?.supported_formats) {
                                addLog('error', `📝 支持的格式: ${supportedFormats}`);
                            }
                            
                            if (errorData.detail?.hint) {
                                addLog('warning', `💡 ${errorData.detail.hint}`);
                            }
                        } catch (e) {
                            showToast(`上传失败: ${xhr.statusText}`, 'error');
                            addLog('error', `❌ 上传失败: ${xhr.statusText}`);
                        }
                        progressContainer.classList.remove('active');
                        return;
                    }

                    const uploadData = JSON.parse(xhr.responseText);
                    progressFill.style.width = '100%';
                    progressText.textContent = '上传完成！';

                    // 显示已上传文件信息
                    showUploadedFileInfo(uploadData, file);
                    showToast('文件上传成功，已自动加入处理队列', 'success');
                    // 自动开始轮询状态
                    if (uploadData.file_id) {
                        startPollingStatus(uploadData.file_id);
                    }
                    
                    // 如果有转换信息，显示在日志中
                    if (uploadData.converted) {
                        addLog('success', `✅ 文件已自动转换: ${uploadData.original_format || ''} → WAV`);
                    }

                    setTimeout(() => {
                        progressContainer.classList.remove('active');
                    }, 1000);
                };

                xhr.onerror = () => {
                    throw new Error('网络错误，上传失败');
                };

                xhr.open('POST', `${API_BASE}/upload`);
                xhr.send(formData);

            } catch (error) {
                showToast(error.message, 'error');
                progressContainer.classList.remove('active');
            }
        }

        // 显示已上传文件信息
        function showUploadedFileInfo(uploadData, file) {
            const infoDiv = document.getElementById('uploadedFileInfo');
            const nameSpan = document.getElementById('uploadedFileName');
            const sizeSpan = document.getElementById('uploadedFileSize');

            currentFileId = uploadData.file_id;

            infoDiv.style.display = 'block';
            nameSpan.textContent = file.name;
            sizeSpan.textContent = formatFileSize(file.size);

            // 清空之前的配置
            document.getElementById('numSpeakers').value = '';
        }

        // 开始分析
        async function startAnalysis() {
            if (!currentFileId) {
                showToast('请先上传文件', 'warning');
                return;
            }

            // 显示处理进度区域
            const logCard = document.getElementById('processLogCard');
            logCard.style.display = 'block';

            const statusDiv = document.getElementById('processStatus');
            statusDiv.innerHTML = `
                <span class="status-indicator status-processing">
                    <span class="status-dot"></span>
                    处理中...
                </span>
            `;

            const progressFill = document.getElementById('processProgressFill');
            const progressText = document.getElementById('processProgressText');
            progressFill.style.width = '10%';
            progressText.textContent = '正在提交任务...';

            // 清空日志
            document.getElementById('logContent').innerHTML = '';
            addLog('info', `开始提交任务: \${currentFileId}`);

            try {
                // 提交处理任务（参数已在上传时传入）
                const modelType = document.getElementById('modelType').value;
                let url = `\${API_BASE}/process/\${currentFileId}?model_type=\${modelType}`;
                addLog('info', `使用模型: \${modelType === 'campplus' ? 'Cam++' : 'SpeechBrain'}`);

                progressFill.style.width = '30%';
                progressText.textContent = '任务已入队，等待处理...';

                const processRes = await fetch(url, { method: 'POST' });
                if (!processRes.ok) throw new Error('提交处理任务失败');

                addLog('success', `任务已提交队列: \${currentFileId}`);
                progressFill.style.width = '50%';

                // 开始轮询任务状态
                startPolling();

                // 滚动到处理进度区域
                logCard.scrollIntoView({ behavior: 'smooth' });

            } catch (error) {
                addLog('error', '错误: ' + error.message);
                statusDiv.innerHTML = `
                    <span class="status-indicator status-failed">
                        <span class="status-dot"></span>
                        处理失败
                    </span>
                `;
                showToast(error.message, 'error');
            }
        }

        // 轮询任务状态
        function startPolling() {
            if (pollingTimer) {
                clearInterval(pollingTimer);
            }

            pollingTimer = setInterval(async () => {
                if (!currentTaskId) return;

                try {
                    const res = await fetch(`${API_BASE}/task/${currentTaskId}`);
                    if (!res.ok) return;

                    const task = await res.json();
                    updateTaskStatus(task);
                    
                    // 如果任务完成，停止轮询
                    if (task.status === 'completed' || task.status === 'failed') {
                        clearInterval(pollingTimer);
                        pollingTimer = null;
                    }

                } catch (error) {
                    console.error('轮询任务状态失败:', error);
                }
            }, 1000);
        }

        // 更新任务状态
        function updateTaskStatus(task) {
            const statusDiv = document.getElementById('processStatus');
            const progressFill = document.getElementById('processProgressFill');
            const progressText = document.getElementById('processProgressText');

            let statusHtml = '';
            let progress = 0;
            let statusText = '';

            switch (task.status) {
                case 'pending':
                    statusHtml = `
                        <span class="status-indicator status-waiting">
                            <span class="status-dot"></span>
                            等待处理
                        </span>
                    `;
                    progress = 30;
                    statusText = '等待处理...';
                    break;

                case 'processing':
                    statusHtml = `
                        <span class="status-indicator status-processing">
                            <span class="status-dot"></span>
                            ${task.message || '处理中...'}
                        </span>
                    `;
                    progress = 50 + Math.random() * 30;
                    statusText = task.message || '处理中...';
                    
                    // 模拟处理步骤的日志
                    if (task.message.includes('说话人分离')) {
                        addLog('processing', '🔊 正在执行说话人分离...');
                    } else if (task.message.includes('语音识别')) {
                        addLog('processing', '🎤 正在执行语音识别...');
                    } else if (task.message.includes('合并')) {
                        addLog('processing', '🔗 正在合并结果...');
                    }
                    break;

                case 'completed':
                    statusHtml = `
                        <span class="status-indicator status-completed">
                            <span class="status-dot"></span>
                            处理完成
                        </span>
                    `;
                    progress = 100;
                    statusText = '处理完成！';
                    addLog('success', '✅ 处理完成！');
                    
                    // 显示结果
                    if (task.result) {
                        showResult(task.result);
                    }
                    break;

                case 'failed':
                    statusHtml = `
                        <span class="status-indicator status-failed">
                            <span class="status-dot"></span>
                            处理失败
                        </span>
                    `;
                    progress = 100;
                    statusText = '处理失败';
                    addLog('error', '❌ ' + task.message);
                    break;
            }

            statusDiv.innerHTML = statusHtml;
            progressFill.style.width = progress + '%';
            progressText.textContent = statusText;
        }

        // 添加日志
        function addLog(type, message) {
            const logContent = document.getElementById('logContent');
            const time = new Date().toLocaleTimeString('zh-CN');
            
            const line = document.createElement('div');
            line.className = `log-line ${type}`;
            line.innerHTML = `
                <span class="log-time">${time}</span>
                ${message}
            `;
            
            logContent.appendChild(line);
            logContent.scrollTop = logContent.scrollHeight;
        }

        // 清空日志
        function clearLog() {
            document.getElementById('logContent').innerHTML = `
                <div class="log-line info">
                    <span class="log-time">${new Date().toLocaleTimeString('zh-CN')}</span>
                    日志已清空
                </div>
            `;
        }

        // 开始轮询任务状态
        let statusPollingTimer = null;

        function startPollingStatus(fileId) {
            if (statusPollingTimer) clearInterval(statusPollingTimer);
            statusPollingTimer = setInterval(async () => {
                try {
                    const res = await fetch(`${API_BASE}/task/${fileId}`);
                    if (res.ok) {
                        const data = await res.json();
                        if (data.status === 'completed' || data.status === 'failed' || data.status === 'invalid') {
                            clearInterval(statusPollingTimer);
                            statusPollingTimer = null;
                            loadTasks();
                            if (data.status === 'completed') {
                                showToast('任务处理完成！', 'success');
                            } else if (data.status === 'invalid') {
                                showToast('任务无效，未识别到有效语音', 'warning');
                            } else {
                                showToast('任务处理失败，请重试', 'error');
                            }
                        }
                    }
                } catch (e) {}
            }, 3000);
        }

        // 重试任务
        async function retryTask(fileId) {
            try {
                const res = await fetch(`${API_BASE}/task/${fileId}/retry`, { method: 'POST' });
                if (!res.ok) {
                    const err = await res.json();
                    showToast('重试失败: ' + (err.detail || err.message), 'error');
                    return;
                }
                const data = await res.json();
                showToast(data.message, 'success');
                loadTasks();
            } catch (error) {
                showToast('重试请求失败: ' + error.message, 'error');
            }
        }

        // 加载任务列表
        async function loadTasks() {
            try {
                const res = await fetch(`${API_BASE}/files`);
                const data = await res.json();

                const taskList = document.getElementById('taskList');
                const files = data.files || [];

                if (files.length === 0) {
                    taskList.innerHTML = `
                        <div class="empty-state">
                            <div class="icon">📭</div>
                            <p>暂无历史任务</p>
                        </div>
                    `;
                    return;
                }

                // 显示所有任务（包括未处理的）
                taskList.innerHTML = files.map(file => `
                    <div class="task-item">
                        <div class="task-info">
                            <div class="task-name">${file.file_id}</div>
                            <div class="task-time">${formatTime(file.created_at)}</div>
                        </div>
                        <div class="task-actions">
                            <span class="status-indicator ${getStatusClass(file.status)}" style="margin-right:8px;">
                                <span class="status-dot"></span>
                                ${getStatusText(file.status)}
                            </span>
                            ${file.status === 'failed' ? `
                                <button class="btn btn-warning btn-sm" onclick="retryTask('${file.file_id}')">🔄 重试</button>
                            ` : ''}
                            <button class="btn btn-secondary btn-sm" onclick="viewTaskLogs('${file.file_id}')">🪵 日志</button>
                            <button class="btn btn-info btn-sm" onclick="viewMeetingSummary('${file.file_id}')">📋 查看纪要</button>
                            <a href="${API_BASE}/result/${file.file_id}" class="btn btn-primary btn-sm" style="text-decoration:none" download>下载 MD</a>
                            <button class="btn btn-danger btn-sm" onclick="deleteTask('${file.file_id}')">删除</button>
                        </div>
                    </div>
                `).join('');

            } catch (error) {
                console.error('加载任务失败:', error);
            }
        }

        function getStatusClass(status) {
            switch (status) {
                case 'new': return 'status-waiting';
                case 'recognizing': return 'status-processing';
                case 'recognized': return 'status-processing';
                case 'generating': return 'status-processing';
                case 'completed': return 'status-completed';
                case 'failed': return 'status-failed';
                case 'invalid': return 'status-failed';
                default: return 'status-waiting';
            }
        }

        function getStatusText(status) {
            switch (status) {
                case 'new': return '待处理';
                case 'recognizing': return '识别中';
                case 'recognized': return '已识别';
                case 'generating': return '生成中';
                case 'completed': return '已完成';
                case 'failed': return '失败';
                case 'invalid': return '无效';
                default: return status;
            }
        }

        async function viewTaskLogs(fileId) {
            try {
                const res = await fetch(`${API_BASE}/task/${fileId}/logs`);
                if (!res.ok) {
                    throw new Error('获取任务日志失败');
                }

                const data = await res.json();
                const logs = data.logs || [];
                const container = document.getElementById('taskLogsModalContent');

                if (logs.length === 0) {
                    container.innerHTML = `
                        <div class="empty-state">
                            <div class="icon">📭</div>
                            <p>暂无任务日志</p>
                        </div>
                    `;
                } else {
                    container.innerHTML = logs.map((log) => `
                        <div class="log-line ${getLogClass(log.level)}">
                            <span class="log-time">${escapeHtml(formatTime(log.created_at))}</span>
                            <strong>[${escapeHtml(log.level || 'INFO')}]</strong>
                            ${escapeHtml(log.message)}
                        </div>
                    `).join('');
                }

                document.getElementById('taskLogsModal').classList.add('active');
            } catch (error) {
                showToast('获取任务日志失败: ' + error.message, 'error');
            }
        }

        function closeTaskLogsModal() {
            document.getElementById('taskLogsModal').classList.remove('active');
        }

        // 查看会议纪要
        async function viewMeetingSummary(fileId) {
            try {
                const res = await fetch(`${API_BASE}/task/${fileId}/meeting-summary`);
                if (!res.ok) {
                    if (res.status === 404) {
                        showToast('暂无会议纪要，请先生成', 'warning');
                    } else {
                        showToast('获取会议纪要失败', 'error');
                    }
                    return;
                }
                const data = await res.json();
                var rMD = function(t) {
  if (!t) return '';
  var lines = t.split('\n'), out = [], i = 0, inPre = false, inUl = false, inOl = false, inTbl = false, tblRows = [];
  var h = function(n, c){ return '<'+n+'>'+c+'</'+n+'>'; };
  var esc = function(s){ return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); };
  var inline = function(s){ return esc(s).replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>').replace(/\*(.+?)\*/g,'<em>$1</em>').replace(/`([^`]+)`/g,'<code>$1</code>'); };
  var flushList = function(type) {
    if (type === 'ul' && inUl) { out.push('</ul>'); inUl = false; }
    if (type === 'ol' && inOl) { out.push('</ol>'); inOl = false; }
  };
  while (i < lines.length) {
    var L = lines[i];
    if (inPre) {
      if (L === '```') { out.push('</code></pre>'); inPre = false; }
      else out.push(L);
      i++; continue;
    }
    if (L.trim() === '') { flushList('ul'); flushList('ol'); i++; continue; }
    if (L.startsWith('```')) { flushList('ul'); flushList('ol'); out.push('<pre><code>'); inPre = true; i++; continue; }
    var hm = L.match(/^(#{1,6})\s+(.*)/);
    if (hm) { flushList('ul'); flushList('ol'); out.push(h('h'+hm[1].length, inline(hm[2]))); i++; continue; }
    if (L.match(/^(\*|-){3,}$/)) { flushList('ul'); flushList('ol'); out.push('<hr>'); i++; continue; }
    if (L.startsWith('> ')) { out.push('<blockquote>'+inline(L.substring(2))+'</blockquote>'); i++; continue; }
    if (L.startsWith('|')) {
      var cells = L.replace(/^\|/,'').replace(/\|$/,'').split('|').map(function(c){ return c.trim(); });
      if (cells.every(function(c){ return /^-+$/.test(c); })) { i++; continue; }
      tblRows.push('<tr>'+cells.map(function(c){ return '<td>'+inline(c)+'</td>'; }).join('')+'</tr>');
      if (!inTbl) inTbl = true;
      i++; continue;
    } else if (inTbl) { out.push('<table><tbody>'+tblRows.join('')+'</tbody></table>'); tblRows=[]; inTbl=false; }
    var liu = L.match(/^[\-\*\+] (.+)/);
    if (liu) {
      flushList('ol');
      if (!inUl) out.push('<ul>');
      inUl = true;
      out.push('<li>'+inline(liu[1])+'</li>');
      i++; continue;
    }
    var lio = L.match(/^\d+\. (.+)/);
    if (lio) {
      flushList('ul');
      if (!inOl) out.push('<ol>');
      inOl = true;
      out.push('<li>'+inline(lio[1])+'</li>');
      i++; continue;
    }
    flushList('ul'); flushList('ol');
    out.push('<p>'+inline(L)+'</p>');
    i++;
  }
  if (inUl) out.push('</ul>');
  if (inOl) out.push('</ol>');
  if (inTbl && tblRows.length) out.push('<table><tbody>'+tblRows.join('')+'</tbody></table>');
  return out.join('\n');
};
            document.getElementById('summaryModalContent').innerHTML = rMD(data.meeting_summary);
                document.getElementById('summaryModal').classList.add('active');
            } catch (error) {
                showToast('获取会议纪要失败: ' + error.message, 'error');
            }
        }

        function closeSummaryModal() {
            document.getElementById('summaryModal').classList.remove('active');
        }

        // 查看结果
        async function viewResult(fileId) {
            try {
                const res = await fetch(`${API_BASE}/result/${fileId}/json`);
                if (!res.ok) {
                    showToast('任务尚未处理完成，请等待', 'warning');
                    return;
                }
                const data = await res.json();
                showResult(data);
            } catch (error) {
                showToast('获取结果失败: ' + error.message, 'error');
            }
        }

        // 显示结果
        function showResult(data) {
            const container = document.getElementById('resultContainer');
            const meta = document.getElementById('resultMeta');
            const content = document.getElementById('conversationContent');

            container.classList.add('active');

            // 元信息
            meta.innerHTML = `
                <div class="meta-item">⏱️ ${data.duration || '未知'}</div>
                <div class="meta-item">👥 说话人: ${data.speakers?.map(s => `
                    <span class="speaker-tag" style="background: ${getSpeakerColor(s)}20; color: ${getSpeakerColor(s)}">
                        ${s}
                    </span>
                `).join('') || '未知'}</div>
            `;

            // 对话内容
            content.innerHTML = data.segments?.map(seg => `
                <div class="conversation-item" style="border-left-color: ${getSpeakerColor(seg.speaker)}">
                    <div class="conversation-header">
                        <div class="speaker-name">
                            <span class="speaker-tag" style="background: ${getSpeakerColor(seg.speaker)}20; color: ${getSpeakerColor(seg.speaker)}">
                                ${seg.speaker}
                            </span>
                        </div>
                        <div class="timestamp">${formatTimestamp(seg.start)} → ${formatTimestamp(seg.end)}</div>
                    </div>
                    <div class="conversation-text">${seg.text}</div>
                </div>
            `).join('') || '<p>暂无内容</p>';

            // 滚动到结果区域
            container.scrollIntoView({ behavior: 'smooth' });
        }


        // 开始识别 - 打开Modal
        let currentProcessFileId = null;

        function openProcessModal(fileId) {
            currentProcessFileId = fileId;
            document.getElementById('processFileId').value = fileId;
            document.getElementById('processModelType').value = 'speechbrain';
            document.getElementById('processNumSpeakers').value = '';
            document.getElementById('processModal').classList.add('active');
        }

        function closeProcessModal() {
            document.getElementById('processModal').classList.remove('active');
            currentProcessFileId = null;
        }

        async function confirmStartProcess() {
            if (!currentProcessFileId) {
                showToast('文件ID无效', 'error');
                return;
            }

            const modelType = document.getElementById('processModelType').value;
            const numSpeakers = document.getElementById('processNumSpeakers').value;
            const btn = document.getElementById('startProcessConfirmBtn');
            btn.disabled = true;
            btn.textContent = '处理中...';

            try {
                let url = `${API_BASE}/process/${currentProcessFileId}?model_type=${modelType}`;
                if (numSpeakers) {
                    url += `&num_speakers=${numSpeakers}`;
                }

                const processRes = await fetch(url, { method: 'POST' });
                if (!processRes.ok) throw new Error('创建处理任务失败');

                showToast('识别任务已启动', 'success');
                closeProcessModal();
                loadTasks();

                // 滚动到历史任务区域
                document.getElementById('taskList').scrollIntoView({ behavior: 'smooth' });

            } catch (error) {
                showToast('启动失败: ' + error.message, 'error');
            } finally {
                btn.disabled = false;
                btn.textContent = '开始识别';
            }
        }

        // 生成会议纪要 - 打开Modal
        let currentMeetingFileId = null;

        function openMeetingModal(fileId) {
            currentMeetingFileId = fileId;
            document.getElementById('meetingOverview').value = '';
            document.getElementById('meetingModal').classList.add('active');
        }

        // 关闭Modal
        function closeMeetingModal() {
            document.getElementById('meetingModal').classList.remove('active');
            currentMeetingFileId = null;
        }

        // 生成会议纪要
        async function generateMeetingSummary() {
            if (!currentMeetingFileId) {
                showToast('文件ID无效', 'error');
                return;
            }

            const meetingOverview = document.getElementById('meetingOverview').value;
            const btn = document.getElementById('generateSummaryBtn');
            btn.disabled = true;
            btn.textContent = '处理中...';

            try {
                // 1. 获取会议记录文件内容
                const res = await fetch(`${API_BASE}/result/${currentMeetingFileId}`);
                if (!res.ok) throw new Error('获取会议记录失败');
                const markdownContent = await res.text();

                // 2. 将内容发送到 meeting-assistant API
                const formData = new FormData();
                // 创建临时文件 - 使用 file_id 作为文件名，使用 text/plain MIME 类型
                const blob = new Blob([markdownContent], { type: 'text/plain' });
                const file = new File([blob], `${currentMeetingFileId}.md`);
                formData.append('file', file);
                formData.append('title', '会议纪要');
                formData.append('meeting_overview', meetingOverview || '暂无概要');

                const uploadRes = await fetch('/api/v1/meeting/upload', {
                    method: 'POST',
                    body: formData
                });

                if (!uploadRes.ok) {
                    const err = await uploadRes.text();
                    throw new Error('上传失败: ' + err);
                }

                showToast('会议纪要生成请求已提交，请注意查收邮件', 'success');
                closeMeetingModal();

            } catch (error) {
                console.error('生成会议纪出错:', error);
                showToast('生成失败: ' + error.message, 'error');
            } finally {
                btn.disabled = false;
                btn.textContent = '生成';
            }
        }

        // 删除任务
        async function deleteTask(fileId) {
            if (!confirm('确定要删除这个任务吗？')) return;

            try {
                const res = await fetch(`${API_BASE}/files/${fileId}`, {
                    method: 'DELETE'
                });

                if (!res.ok) throw new Error('删除失败');

                showToast('删除成功', 'success');
                loadTasks();

                const container = document.getElementById('resultContainer');
                const resultMeta = document.getElementById('resultMeta');
                if (resultMeta.textContent.includes(fileId)) {
                    container.classList.remove('active');
                }

            } catch (error) {
                showToast(error.message, 'error');
            }
        }

        // 工具函数
        function formatFileSize(bytes) {
            if (bytes === 0) return '0 Bytes';
            const k = 1024;
            const sizes = ['Bytes', 'KB', 'MB', 'GB'];
            const i = Math.floor(Math.log(bytes) / Math.log(k));
            return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
        }

        function formatTime(timestamp) {
            if (!timestamp) return '未知时间';
            const date = new Date(timestamp);
            return date.toLocaleString('zh-CN');
        }

        function formatTimestamp(seconds) {
            const h = Math.floor(seconds / 3600);
            const m = Math.floor((seconds % 3600) / 60);
            const s = Math.floor(seconds % 60);
            return `${h.toString().padStart(2, '0')}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
        }

        function getSpeakerColor(speaker) {
            const colors = ['#667eea', '#764ba2', '#f093fb', '#f5576c', '#4facfe', '#00f2fe'];
            const index = parseInt(speaker.replace(/\D/g, '')) || 0;
            return colors[index % colors.length];
        }

        function showToast(message, type = 'info') {
            const toast = document.getElementById('toast');
            toast.textContent = message;
            toast.className = `toast ${type} show`;

            setTimeout(() => {
                toast.classList.remove('show');
            }, 3000);
        }
    
