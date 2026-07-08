import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, cancelTask, getModels, listTasks } from '../api/client';
import type { ModelOption, TaskSummary } from '../api/types';
import { formatDateTime, taskStatusMeta } from '../utils';

const POLL_INTERVAL_MS = 30_000; // 30 seconds

const RUNNING_STATUSES = ['PENDING', 'DISCOVERING', 'QUEUED', 'PROCESSING', 'AGGREGATING', 'CANCELLING'];

export default function RunningTasks() {
  const navigate = useNavigate();
  const [items, setItems] = useState<TaskSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastRefresh, setLastRefresh] = useState<Date | null>(null);
  const [cancelingId, setCancelingId] = useState<string | null>(null);
  const [, setTick] = useState(0);
  const [models, setModels] = useState<ModelOption[]>([]);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const tickIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    getModels().then(setModels).catch(() => {
      // 加载失败时回退为空列表，模型列将直接展示原始 model_id
    });
  }, []);

  const modelMap: Record<string, string> = {};
  for (const m of models) modelMap[m.id] = m.name;

  const fetchRunning = useCallback(async () => {
    try {
      // Fetch all running tasks by querying each status
      const results = await Promise.all(
        RUNNING_STATUSES.map((s) =>
          listTasks({ status: s as TaskSummary['status'], page: 1, page_size: 100 })
        )
      );
      const all = results.flatMap((r) => r.items);
      // Sort by created_at descending
      all.sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime());
      setItems(all);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败');
    } finally {
      setLoading(false);
      setLastRefresh(new Date());
    }
  }, []);

  useEffect(() => {
    fetchRunning();
    intervalRef.current = setInterval(fetchRunning, POLL_INTERVAL_MS);
    // Tick every second to update the "last refresh" display
    tickIntervalRef.current = setInterval(() => setTick(t => t + 1), 1000);
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
      if (tickIntervalRef.current) clearInterval(tickIntervalRef.current);
    };
  }, [fetchRunning]);

  const handleCancel = async (taskId: string) => {
    setCancelingId(taskId);
    try {
      await cancelTask(taskId);
      fetchRunning();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '取消失败');
    } finally {
      setCancelingId(null);
    }
  };

  const secondsSinceRefresh = lastRefresh
    ? Math.floor((Date.now() - lastRefresh.getTime()) / 1000)
    : 0;

  return (
    <div>
      <div className="card">
        <div className="flex-between">
          <h2 className="card-title" style={{ marginBottom: 0, paddingBottom: 0, borderBottom: 'none' }}>
            运行中任务
          </h2>
          <div className="flex items-center gap-2">
            <span className="text-secondary text-sm">
              {lastRefresh ? `上次刷新: ${secondsSinceRefresh}s 前` : ''}
            </span>
            <button className="btn btn-sm" onClick={fetchRunning}>刷新</button>
          </div>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="card">
        {loading ? (
          <div className="loading">加载中…</div>
        ) : items.length === 0 ? (
          <div className="empty-state">
            暂无运行中的任务
            <div style={{ marginTop: '12px' }} className="text-secondary text-sm">
              每 30 秒自动刷新
            </div>
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>创建时间</th>
                <th>比赛 ID</th>
                <th>模型</th>
                <th>状态</th>
                <th>进度</th>
                <th>文件</th>
                <th>开始时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((t) => {
                const meta = taskStatusMeta(t.status);
                return (
                  <tr
                    key={t.id}
                    onClick={() => navigate(`/tasks/${t.id}`)}
                    style={{ cursor: 'pointer' }}
                  >
                    <td className="text-sm">{formatDateTime(t.created_at)}</td>
                    <td>{t.match_id || '—'}</td>
                    <td>
                      <span className="mono text-sm" title={t.model_id}>
                        {modelMap[t.model_id] || t.model_id || '—'}
                      </span>
                    </td>
                    <td>
                      <span className={`status-dot ${meta.dot}`} />
                      <span className={`badge ${meta.badge}`}>{meta.label}</span>
                    </td>
                    <td style={{ minWidth: '120px' }}>
                      <div className="flex items-center" style={{ gap: '8px' }}>
                        <div className="progress-bar" style={{ flex: 1, minWidth: '60px' }}>
                          <div
                            className="progress-bar-fill"
                            style={{ width: `${t.progress}%` }}
                          />
                        </div>
                        <span className="text-sm">{t.progress}%</span>
                      </div>
                    </td>
                    <td className="text-sm">
                      {t.completed_files}/{t.total_files}
                      {t.failed_files > 0 && (
                        <span className="error-text"> ({t.failed_files} 失败)</span>
                      )}
                    </td>
                    <td className="text-sm">{formatDateTime(t.started_at)}</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      {t.status !== 'CANCELLING' && (
                        <button
                          className="btn btn-sm btn-danger"
                          onClick={() => handleCancel(t.id)}
                          disabled={cancelingId === t.id}
                        >
                          {cancelingId === t.id ? '取消中…' : '取消'}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {items.length > 0 && (
        <div className="text-secondary text-sm" style={{ textAlign: 'center', padding: '8px' }}>
          每 30 秒自动刷新任务状态
        </div>
      )}
    </div>
  );
}
