import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, analyzeMatch, deleteMatch, getMatch, getModels, getPreprocessingDefaults, listMatches } from '../api/client';
import type { AnalyzeMatchRequest, MatchDetail, MatchSummary, ModelOption } from '../api/types';
import { formatBytes, formatDateTime, formatDuration } from '../utils';

export default function Matches() {
  const navigate = useNavigate();
  const [items, setItems] = useState<MatchSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);
  const [keyword, setKeyword] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [analyzingId, setAnalyzingId] = useState<string | null>(null);
  const [defaultPreprocessing, setDefaultPreprocessing] = useState<AnalyzeMatchRequest>({
    preprocessing_mode: 'token_budget',
    max_video_tokens: 200000,
    min_frames: 16,
    model_ids: [],
  });
  // 一键分析模态框状态
  const [analyzeTarget, setAnalyzeTarget] = useState<MatchSummary | null>(null);
  const [models, setModels] = useState<ModelOption[]>([]);
  const [selectedModelIds, setSelectedModelIds] = useState<string[]>([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  useEffect(() => {
    getPreprocessingDefaults().then((defaults) => {
      setDefaultPreprocessing({
        preprocessing_mode: defaults.mode,
        max_video_tokens: defaults.max_video_tokens,
        min_frames: defaults.min_frames,
        fps: defaults.fps,
        model_ids: [],
      });
    }).catch(() => {
      // Fallback to defaults already set if API fails
    });
  }, []);

  const fetchMatches = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listMatches({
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
  }, [keyword, page, pageSize]);

  useEffect(() => {
    fetchMatches();
  }, [fetchMatches]);

  // Poll while any match has an active task.
  useEffect(() => {
    if (!items.some((m) => m.active_task_ids.length > 0)) return;
    const timer = setInterval(fetchMatches, 5000);
    return () => clearInterval(timer);
  }, [items, fetchMatches]);

  const toggleModel = (id: string) => {
    setSelectedModelIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  const openAnalyzeModal = (match: MatchSummary) => {
    setAnalyzeTarget(match);
    setSelectedModelIds([]);
    setModalError(null);
    setModels([]);
    setModelsLoading(true);
    getModels()
      .then((opts) => {
        setModels(opts);
      })
      .catch(() => {
        setModalError('模型列表加载失败，请关闭后重试');
      })
      .finally(() => setModelsLoading(false));
  };

  const closeModal = () => {
    if (submitting) return;
    setAnalyzeTarget(null);
    setModalError(null);
  };

  const confirmAnalyze = async () => {
    if (!analyzeTarget || selectedModelIds.length === 0) return;
    setSubmitting(true);
    setAnalyzingId(analyzeTarget.id);
    setModalError(null);
    try {
      await analyzeMatch(
        analyzeTarget.id,
        { ...defaultPreprocessing, model_ids: selectedModelIds },
        `analyze-${analyzeTarget.id}-${Date.now()}`,
      );
      navigate('/tasks');
    } catch (e) {
      setModalError(e instanceof ApiError ? e.message : '启动分析失败');
    } finally {
      setSubmitting(false);
      setAnalyzingId(null);
    }
  };

  const handleDelete = async (matchPk: string, matchId: string) => {
    if (!confirm(`确认删除比赛 "${matchId}"？TOS 中的视频文件也将被删除。`)) return;
    try {
      await deleteMatch(matchPk);
      fetchMatches();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '删除失败');
    }
  };

  const totalPages = Math.ceil(total / pageSize) || 1;

  return (
    <div>
      <div className="card">
        <h2 className="card-title">视频库</h2>
        <div className="form-row mb-4">
          <div className="form-group">
            <input
              className="form-input"
              type="text"
              value={keyword}
              onChange={(e) => { setKeyword(e.target.value); setPage(1); }}
              placeholder="搜索比赛 ID…"
              onKeyDown={(e) => e.key === 'Enter' && fetchMatches()}
            />
          </div>
          <div className="form-group" style={{ flex: '0 0 auto' }}>
            <button className="btn btn-primary" onClick={fetchMatches}>搜索</button>
          </div>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="card">
        {loading ? (
          <div className="loading">加载中…</div>
        ) : items.length === 0 ? (
          <div className="empty-state">
            暂无已上传视频
            <div style={{ marginTop: '12px' }}>
              <button className="btn btn-primary" onClick={() => navigate('/upload')}>
                去上传视频
              </button>
            </div>
          </div>
        ) : (
          <>
            <table className="table">
              <thead>
                <tr>
                  <th>上传时间</th>
                  <th>比赛 ID</th>
                  <th>视频数</th>
                  <th>总大小</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {items.map((m) => (
                  <MatchRow
                    key={m.id}
                    match={m}
                    expanded={expandedId === m.id}
                    onToggle={() => setExpandedId(expandedId === m.id ? null : m.id)}
                    onAnalyze={() => openAnalyzeModal(m)}
                    onDelete={() => handleDelete(m.id, m.match_id)}
                    analyzing={analyzingId === m.id}
                  />
                ))}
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

      {analyzeTarget && (
        <div className="modal-overlay" onClick={closeModal}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="card-title" style={{ margin: 0, border: 'none', padding: '0' }}>
                一键分析
              </h3>
            </div>
            <div className="modal-body">
              <div className="form-group">
                <label className="form-label">比赛 ID</label>
                <div className="text-sm">{analyzeTarget.match_id}</div>
              </div>
              <div className="form-group">
                <label className="form-label">
                  分析模型（已选 {selectedModelIds.length} 个，可多选）
                </label>
                {modelsLoading ? (
                  <div className="loading" style={{ padding: '8px 0' }}>加载模型列表…</div>
                ) : models.length === 0 ? (
                  <div className="text-secondary text-sm">无可用模型</div>
                ) : (
                  <div className="check-list">
                    {models.map((m) => {
                      const checked = selectedModelIds.includes(m.id);
                      return (
                        <label
                          key={m.id}
                          className={`check-list-item${checked ? ' check-list-item-checked' : ''}`}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleModel(m.id)}
                            disabled={submitting}
                          />
                          <span>{m.name}</span>
                        </label>
                      );
                    })}
                  </div>
                )}
                <div className="form-hint">模型清单由后端环境变量 ARK_MODEL_OPTIONS 配置。</div>
              </div>
              <div className="form-group">
                <label className="form-label">已选模型</label>
                {selectedModelIds.length === 0 ? (
                  <div className="text-secondary text-sm">未选择模型</div>
                ) : (
                  <div className="flex" style={{ flexWrap: 'wrap', gap: '6px' }}>
                    {selectedModelIds.map((id) => {
                      const opt = models.find((m) => m.id === id);
                      return (
                        <span key={id} className="chip">
                          {opt ? opt.name : id}
                          <button
                            type="button"
                            className="chip-remove"
                            onClick={() => toggleModel(id)}
                            disabled={submitting}
                            aria-label={`移除 ${opt ? opt.name : id}`}
                          >
                            ×
                          </button>
                        </span>
                      );
                    })}
                  </div>
                )}
              </div>
              {modalError && <div className="alert alert-danger">{modalError}</div>}
            </div>
            <div className="modal-footer">
              <button className="btn" onClick={closeModal} disabled={submitting}>
                取消
              </button>
              <button
                className="btn btn-primary"
                onClick={confirmAnalyze}
                disabled={submitting || modelsLoading || selectedModelIds.length === 0}
              >
                {submitting ? '分析中…' : '开始分析'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function MatchRow({
  match,
  expanded,
  onToggle,
  onAnalyze,
  onDelete,
  analyzing,
}: {
  match: MatchSummary;
  expanded: boolean;
  onToggle: () => void;
  onAnalyze: () => void;
  onDelete: () => void;
  analyzing: boolean;
}) {
  const [detail, setDetail] = useState<MatchDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const isAnalyzing = match.active_task_ids.length > 0;

  useEffect(() => {
    if (!expanded || detail) return;
    let cancelled = false;
    setLoadingDetail(true);
    getMatch(match.id)
      .then((d) => { if (!cancelled) setDetail(d); })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoadingDetail(false); });
    return () => { cancelled = true; };
  }, [expanded, match.id, detail]);

  return (
    <>
      <tr style={{ cursor: 'pointer' }} onClick={onToggle}>
        <td className="text-sm">{formatDateTime(match.created_at)}</td>
        <td>{match.match_id}</td>
        <td>{match.video_count}</td>
        <td>{formatBytes(match.total_size_bytes)}</td>
        <td>
          {isAnalyzing ? (
            <span className="badge badge-processing">分析中({match.active_task_ids.length})</span>
          ) : (
            <span className="badge badge-success">{match.status}</span>
          )}
        </td>
        <td onClick={(e) => e.stopPropagation()}>
          <div className="flex gap-2">
            <button
              className="btn btn-sm btn-primary"
              onClick={onAnalyze}
              disabled={isAnalyzing || analyzing}
            >
              {isAnalyzing ? '分析中' : analyzing ? '分析中…' : '一键分析'}
            </button>
            <button
              className="btn btn-sm btn-danger"
              onClick={onDelete}
              disabled={isAnalyzing}
              title={isAnalyzing ? '请先取消分析任务并等待任务结束' : undefined}
            >
              删除
            </button>
          </div>
        </td>
      </tr>
      {expanded && (
        <tr>
          <td colSpan={6} style={{ background: 'var(--color-bg)', padding: '16px' }}>
            {loadingDetail ? (
              <div className="loading">加载视频列表…</div>
            ) : detail ? (
              <table className="table" style={{ background: 'var(--color-surface)' }}>
                <thead>
                  <tr>
                    <th>序号</th>
                    <th>文件名</th>
                    <th>原始文件名</th>
                    <th>大小</th>
                    <th>格式</th>
                    <th>时长</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.videos.map((v) => (
                    <tr key={v.sequence}>
                      <td>{v.sequence}</td>
                      <td className="mono">{v.filename}</td>
                      <td className="mono text-secondary">{v.original_filename}</td>
                      <td>{formatBytes(v.size_bytes)}</td>
                      <td><span className="badge badge-p1">{v.format}</span></td>
                      <td className="text-sm text-secondary">
                        {formatDuration(v.duration_ms)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="text-secondary">无法加载详情</div>
            )}
          </td>
        </tr>
      )}
    </>
  );
}
