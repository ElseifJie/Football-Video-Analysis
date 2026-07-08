import { useCallback, useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import {
  cancelTask,
  exportTaskUrl,
  getTask,
  getTaskRawOutput,
  retryTask,
} from '../api/client';
import type { TaskDetail } from '../api/types';
import { fileStatusMeta, formatDateTime, formatDuration, isTerminalTask, taskStatusMeta } from '../utils';

export default function TaskResult() {
  const { taskId } = useParams<{ taskId: string }>();
  const [task, setTask] = useState<TaskDetail | null>(null);
  const [rawOutputs, setRawOutputs] = useState<Array<{
    video_id: string;
    sequence: number;
    filename: string;
    raw_output: string | null;
  }> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchTask = useCallback(async () => {
    if (!taskId) return;
    try {
      const [t, raw] = await Promise.all([getTask(taskId), getTaskRawOutput(taskId)]);
      setTask(t);
      setRawOutputs(raw.videos);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, [taskId]);

  useEffect(() => {
    fetchTask();
  }, [fetchTask]);

  // Poll every 2 seconds while task is non-terminal.
  useEffect(() => {
    if (!task || isTerminalTask(task.status)) return;
    const timer = setInterval(fetchTask, 2000);
    return () => clearInterval(timer);
  }, [task, fetchTask]);

  const handleCancel = async () => {
    if (!taskId) return;
    try {
      await cancelTask(taskId);
      fetchTask();
    } catch (e) {
      setError(e instanceof Error ? e.message : '取消失败');
    }
  };

  const handleRetry = async () => {
    if (!taskId) return;
    try {
      await retryTask(taskId);
      fetchTask();
    } catch (e) {
      setError(e instanceof Error ? e.message : '重试失败');
    }
  };

  if (loading) return <div className="loading">加载中…</div>;
  if (error && !task) return <div className="alert alert-danger">{error}</div>;
  if (!task) return <div className="empty-state">未找到任务</div>;

  const meta = taskStatusMeta(task.status);
  const hasFailures = task.failed_files > 0 || task.status === 'PARTIAL_FAILED';
  const canCancel = !isTerminalTask(task.status) && !task.cancel_requested;
  const canRetry = task.status === 'PARTIAL_FAILED' || task.status === 'FAILED' || task.status === 'CANCELLED';

  return (
    <div>
      {error && <div className="alert alert-danger">{error}</div>}

      {/* Task summary */}
      <div className="card">
        <div className="flex-between mb-4">
          <h2 className="card-title" style={{ margin: 0, border: 'none', padding: 0 }}>
            任务概要
          </h2>
          <div className="flex gap-2">
            {canCancel && (
              <button className="btn btn-danger btn-sm" onClick={handleCancel}>
                取消任务
              </button>
            )}
            {canRetry && (
              <button className="btn btn-sm" onClick={handleRetry}>
                重试失败文件
              </button>
            )}
            <a
              className="btn btn-primary btn-sm"
              href={exportTaskUrl(task.id)}
              download
              style={{ textDecoration: 'none' }}
            >
              下载 JSON
            </a>
          </div>
        </div>
        <div className="flex-between mb-2">
          <div className="flex items-center gap-2">
            <span className={`status-dot ${meta.dot}`} />
            <span className={`badge ${meta.badge}`}>{meta.label}</span>
            {task.cancel_requested && (
              <span className="badge badge-warning">取消请求中</span>
            )}
            {task.match_id && (
              <span className="badge badge-p0">比赛: {task.match_id}</span>
            )}
          </div>
          <span className="text-secondary text-sm">
            创建于 {formatDateTime(task.created_at)}
          </span>
        </div>
        <div className="progress-bar mb-2">
          <div className="progress-bar-fill" style={{ width: `${task.progress}%` }} />
        </div>
        <div className="flex-between text-sm text-secondary">
          <span>进度: {task.progress}% · 文件: {task.completed_files}/{task.total_files} 完成</span>
          {task.started_at && (
            <span>开始: {formatDateTime(task.started_at)}</span>
          )}
        </div>
      </div>

      {/* Task details */}
      <div className="card">
        <h2 className="card-title">任务详情</h2>
        <table className="table">
          <tbody>
            <tr><th>模型</th><td className="mono">{task.model_id}</td></tr>
            <tr><th>事件规则版本</th><td className="mono">{task.event_rule_version}</td></tr>
            <tr><th>提示词模板</th><td>{task.prompt_name_snapshot}</td></tr>
        <tr><th>预处理模式</th><td className="mono">{task.preprocess_mode}</td></tr>
        <tr><th>TOS URI</th><td className="mono">{task.tos_uri}</td></tr>
        <tr><th>任务ID</th><td className="mono">{task.id}</td></tr>
        {task.error_code && (
          <tr><th>错误</th><td className="error-text">{task.error_code}: {task.error_message}</td></tr>
        )}
        {task.finished_at && (
          <tr><th>完成时间</th><td>{formatDateTime(task.finished_at)}</td></tr>
        )}
        </tbody>
        </table>
      </div>

      {/* File status list */}
      <div className="card">
        <h2 className="card-title">文件状态</h2>
        {hasFailures && (
          <div className="alert alert-warning">
            ⚠ 结果不完整：{task.failed_files} 个文件处理失败，缺失部分事件可能未识别。
          </div>
        )}
        <table className="table">
          <thead>
            <tr>
              <th>序号</th>
              <th>文件名</th>
              <th>状态</th>
              <th>进度</th>
              <th>时长</th>
              <th>尝试次数</th>
            </tr>
          </thead>
          <tbody>
            {task.videos.map((v) => {
              const fm = fileStatusMeta(v.status);
              return (
                <tr key={v.id}>
                  <td>{v.sequence}</td>
                  <td className="mono">{v.filename}</td>
                  <td><span className={`badge ${fm.badge}`}>{fm.label}</span></td>
                  <td>{v.progress}%</td>
                  <td>{formatDuration(v.duration_ms)}</td>
                  <td>{v.attempt_count}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Model raw output */}
      <div className="card">
        <h2 className="card-title">模型输出结果</h2>
        {rawOutputs && rawOutputs.length > 0 ? (
          <div>
            {rawOutputs.map((video) => (
              <div key={video.video_id} style={{ marginBottom: '24px' }}>
                <h3 style={{ fontSize: '15px', marginBottom: '8px', paddingBottom: '4px', borderBottom: '1px solid #e5e7eb' }}>
                  分片 {String(video.sequence).padStart(3, '0')} - {video.filename}
                </h3>
                {video.raw_output ? (
                  <pre style={{
                    whiteSpace: 'pre-wrap',
                    wordWrap: 'break-word',
                    background: '#f8f9fa',
                    padding: '16px',
                    borderRadius: '6px',
                    fontSize: '13px',
                    lineHeight: '1.6',
                    maxHeight: '600px',
                    overflowY: 'auto',
                    margin: 0,
                  }}>
                    {video.raw_output}
                  </pre>
                ) : (
                  <div className="text-secondary text-sm">暂无输出</div>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="empty-state">暂无分析结果</div>
        )}
      </div>
    </div>
  );
}
