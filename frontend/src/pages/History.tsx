import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { listTasks } from '../api/client';
import type { TaskStatus, TaskSummary } from '../api/types';
import { formatDateTime, taskStatusMeta } from '../utils';

const STATUS_OPTIONS: Array<{ value: string; label: string }> = [
  { value: '', label: '全部状态' },
  { value: 'PENDING', label: '待处理' },
  { value: 'PROCESSING', label: '处理中' },
  { value: 'SUCCEEDED', label: '成功' },
  { value: 'PARTIAL_FAILED', label: '部分失败' },
  { value: 'FAILED', label: '失败' },
  { value: 'CANCELLED', label: '已取消' },
];

export default function History() {
  const navigate = useNavigate();
  const [items, setItems] = useState<TaskSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);
  const [status, setStatus] = useState('');
  const [keyword, setKeyword] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchTasks = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listTasks({
        status: status ? (status as TaskStatus) : undefined,
        keyword: keyword || undefined,
        page,
        page_size: pageSize,
      });
      setItems(res.items);
      setTotal(res.total);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, [status, keyword, page, pageSize]);

  useEffect(() => {
    fetchTasks();
  }, [fetchTasks]);

  const totalPages = Math.ceil(total / pageSize) || 1;

  return (
    <div>
      <div className="card">
        <h2 className="card-title">历史任务</h2>
        <div className="form-row mb-4">
          <div className="form-group" style={{ flex: '0 0 140px' }}>
            <select
              className="form-select"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value);
                setPage(1);
              }}
            >
              {STATUS_OPTIONS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
          <div className="form-group">
            <input
              className="form-input"
              type="text"
              value={keyword}
              onChange={(e) => {
                setKeyword(e.target.value);
                setPage(1);
              }}
              placeholder="搜索比赛 ID 或 TOS URI…"
            />
          </div>
          <div className="form-group" style={{ flex: '0 0 auto' }}>
            <button className="btn btn-primary" onClick={fetchTasks}>
              搜索
            </button>
          </div>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="card">
        {loading ? (
          <div className="loading">加载中…</div>
        ) : items.length === 0 ? (
          <div className="empty-state">暂无任务记录</div>
        ) : (
          <>
            <table className="table">
              <thead>
                <tr>
                  <th>创建时间</th>
                  <th>比赛 ID</th>
                  <th>状态</th>
                  <th>进度</th>
                  <th>文件</th>
                  <th>TOS URI</th>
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
                        <span className={`status-dot ${meta.dot}`} />
                        <span className={`badge ${meta.badge}`}>{meta.label}</span>
                      </td>
                      <td>{t.progress}%</td>
                      <td className="text-sm">
                        {t.completed_files}/{t.total_files}
                        {t.failed_files > 0 && (
                          <span className="error-text"> ({t.failed_files} 失败)</span>
                        )}
                      </td>
                      <td className="mono text-sm text-secondary" style={{ maxWidth: '300px', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {t.tos_uri}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <div className="flex-between mt-4">
              <span className="text-secondary text-sm">
                共 {total} 条记录，第 {page}/{totalPages} 页
              </span>
              <div className="flex gap-2">
                <button
                  className="btn btn-sm"
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  disabled={page <= 1}
                >
                  上一页
                </button>
                <button
                  className="btn btn-sm"
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  disabled={page >= totalPages}
                >
                  下一页
                </button>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
