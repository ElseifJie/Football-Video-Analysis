import { useCallback, useEffect, useState } from 'react';
import { deleteTask, exportTaskUrl, getModels, listTasks } from '../api/client';
import type { ModelOption, TaskSummary } from '../api/types';
import { formatDateTimeDash, formatDurationMinutesSeconds, taskStatusMeta } from '../utils';

const TERMINAL_STATUSES = ['SUCCEEDED', 'PARTIAL_FAILED', 'FAILED', 'CANCELLED'];

export default function Results() {
  const [items, setItems] = useState<TaskSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [models, setModels] = useState<ModelOption[]>([]);

  useEffect(() => {
    getModels().then(setModels).catch(() => {
      // 加载失败时回退为空列表，模型列将直接展示原始 model_id
    });
  }, []);

  const modelMap: Record<string, string> = {};
  for (const m of models) modelMap[m.id] = m.name;

  const fetchResults = useCallback(async () => {
    setLoading(true);
    try {
      // Fetch all terminal-status tasks
      const results = await Promise.all(
        TERMINAL_STATUSES.map((s) =>
          listTasks({ status: s as TaskSummary['status'], page, page_size: pageSize })
        )
      );
      const all = results.flatMap((r) => r.items);
      all.sort((a, b) => {
        const da = new Date(b.finished_at || b.created_at).getTime();
        const db = new Date(a.finished_at || a.created_at).getTime();
        return da - db;
      });
      setItems(all);
      setTotal(results.reduce((sum, r) => sum + r.total, 0));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, [page, pageSize]);

  useEffect(() => {
    fetchResults();
  }, [fetchResults]);

  const handleDelete = async (taskId: string) => {
    if (!window.confirm('确定要删除这个分析结果吗？此操作不可恢复。')) {
      return;
    }
    try {
      await deleteTask(taskId);
      fetchResults();
    } catch (e) {
      setError(e instanceof Error ? e.message : '删除失败');
    }
  };

  const totalPages = Math.ceil(total / pageSize) || 1;

  return (
    <div>
      <div className="card">
        <h2 className="card-title">分析结果</h2>
        <div className="text-secondary text-sm mb-4">
          显示所有已完成的分析任务（按完成时间倒序）
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="card">
        {loading ? (
          <div className="loading">加载中…</div>
        ) : items.length === 0 ? (
          <div className="empty-state">暂无分析结果</div>
        ) : (
          <>
            <table className="table">
              <thead>
                <tr>
                  <th>比赛 ID</th>
                  <th>任务使用模型</th>
                  <th>任务开始时间</th>
                  <th>任务完成时间</th>
                  <th>总耗时</th>
                  <th>状态</th>
                  <th>文件</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {items.map((t) => {
                  const meta = taskStatusMeta(t.status);
                  return (
                    <tr key={t.id}>
                      <td>{t.match_id || '—'}</td>
                      <td>
                        <span className="mono text-sm" title={t.model_id}>
                          {modelMap[t.model_id] || t.model_id}
                        </span>
                      </td>
                      <td className="text-sm">{formatDateTimeDash(t.started_at)}</td>
                      <td className="text-sm">{formatDateTimeDash(t.finished_at)}</td>
                      <td className="text-sm">
                        {formatDurationMinutesSeconds(t.started_at, t.finished_at)}
                      </td>
                      <td>
                        <span className={`status-dot ${meta.dot}`} />
                        <span className={`badge ${meta.badge}`}>{meta.label}</span>
                      </td>
                      <td className="text-sm">
                        {t.completed_files}/{t.total_files}
                        {t.failed_files > 0 && (
                          <span className="error-text"> ({t.failed_files} 失败)</span>
                        )}
                      </td>
                      <td>
                        <div className="flex gap-2">
                          <a
                            className="btn btn-sm btn-primary"
                            href={`/results/${t.id}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            style={{ textDecoration: 'none' }}
                          >
                            在线查看
                          </a>
                          {(t.status === 'SUCCEEDED' || t.status === 'PARTIAL_FAILED') && (
                            <a
                              className="btn btn-sm"
                              href={exportTaskUrl(t.id)}
                              download
                            >
                              下载
                            </a>
                          )}
                          <button
                            className="btn btn-sm btn-danger"
                            onClick={() => handleDelete(t.id)}
                          >
                            删除
                          </button>
                        </div>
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
