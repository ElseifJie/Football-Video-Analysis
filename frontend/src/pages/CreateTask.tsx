import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, createTask, getPreprocessingDefaults, listPromptTemplates, previewTos } from '../api/client';
import type { PreprocessingConfig, PromptTemplateOut, TosPreviewResponse } from '../api/types';
import { formatBytes } from '../utils';

export default function CreateTask() {
  const navigate = useNavigate();
  const [tosUri, setTosUri] = useState('');
  const [preview, setPreview] = useState<TosPreviewResponse | null>(null);
  const [templates, setTemplates] = useState<PromptTemplateOut[]>([]);
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>('');
  const [selectedTemplate, setSelectedTemplate] = useState<PromptTemplateOut | null>(null);
  const [preprocessing, setPreprocessing] = useState<PreprocessingConfig>({
    mode: 'token_budget',
    max_video_tokens: 200000,
    min_frames: 16,
  });
  const [scanning, setScanning] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);

  useEffect(() => {
    getPreprocessingDefaults().then((defaults) => {
      setPreprocessing(defaults);
    }).catch(() => {
      // Fallback to defaults already set if API fails
    });
  }, []);

  const handleScan = async () => {
    if (!tosUri.trim()) {
      setError('请输入 TOS URI');
      return;
    }
    setError(null);
    setScanning(true);
    setPreview(null);
    try {
      const res = await previewTos(tosUri.trim());
      setPreview(res);
      // Also load templates for selection.
      const tpls = await listPromptTemplates();
      setTemplates(tpls);
      const def = tpls.find((t) => t.is_default) || tpls[0];
      if (def) {
        setSelectedTemplateId(def.id);
        setSelectedTemplate(def);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '扫描失败，请检查 TOS URI');
    } finally {
      setScanning(false);
    }
  };

  const handleTemplateChange = (id: string) => {
    setSelectedTemplateId(id);
    const t = templates.find((t) => t.id === id) || null;
    setSelectedTemplate(t);
  };

  const handleSubmit = async () => {
    if (!preview?.valid) {
      setError('请先扫描目录并确认文件清单');
      return;
    }
    if (!confirmed) {
      setError('请确认文件清单后再创建任务');
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const task = await createTask(
        {
          tos_uri: tosUri.trim(),
          prompt_template_id: selectedTemplateId || undefined,
          preprocessing,
        },
        `create-${Date.now()}`,
      );
      navigate(`/tasks/${task.id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '创建任务失败');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div>
      <div className="card">
        <h2 className="card-title">创建分析任务</h2>
        <div className="form-group">
          <label className="form-label">TOS 目录 URI</label>
          <div className="flex" style={{ gap: '8px' }}>
            <input
              className="form-input"
              type="text"
              value={tosUri}
              onChange={(e) => setTosUri(e.target.value)}
              placeholder="tos://bucket/prefix/"
              onKeyDown={(e) => e.key === 'Enter' && handleScan()}
            />
            <button className="btn btn-primary" onClick={handleScan} disabled={scanning}>
              {scanning ? '扫描中…' : '扫描目录'}
            </button>
          </div>
          <div className="form-hint">
            输入 TOS 目录地址（如 <code className="mono">tos://my-bucket/matches/m1/</code>），系统将自动识别同一场比赛的视频文件。
          </div>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      {preview && (
        <div className="card">
          <h2 className="card-title">
            文件清单
            {preview.match_id && (
              <span className="badge badge-p0" style={{ marginLeft: '8px' }}>
                比赛ID: {preview.match_id}
              </span>
            )}
          </h2>
          {preview.warnings.length > 0 && (
            <div className="alert alert-warning">
              {preview.warnings.map((w, i) => (
                <div key={i}>⚠ {w}</div>
              ))}
            </div>
          )}
          {preview.errors.length > 0 && (
            <div className="alert alert-danger">
              {preview.errors.map((e, i) => (
                <div key={i}>✗ {e}</div>
              ))}
            </div>
          )}
          {preview.valid && preview.files.length > 0 && (
            <>
              <table className="table">
                <thead>
                  <tr>
                    <th>序号</th>
                    <th>文件名</th>
                    <th>大小</th>
                    <th>格式</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.files.map((f) => (
                    <tr key={f.sequence}>
                      <td>{f.sequence}</td>
                      <td className="mono">{f.filename}</td>
                      <td>{formatBytes(f.size_bytes)}</td>
                      <td><span className="badge badge-p1">{f.format}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <label className="flex items-center" style={{ gap: '8px', marginTop: '12px', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                />
                <span>我已确认文件清单正确无误</span>
              </label>
            </>
          )}
        </div>
      )}

      {preview?.valid && (
        <>
          <div className="card">
            <h2 className="card-title">提示词模板</h2>
            <div className="form-group">
              <label className="form-label">选择模板</label>
              <select
                className="form-select"
                value={selectedTemplateId}
                onChange={(e) => handleTemplateChange(e.target.value)}
              >
                <option value="">（使用默认模板）</option>
                {templates.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}{t.is_default ? ' ★默认' : ''}
                  </option>
                ))}
              </select>
            </div>
            {selectedTemplate && (
              <div className="form-group">
                <label className="form-label">模板内容（只读预览）</label>
                <textarea className="form-textarea" value={selectedTemplate.content} readOnly />
              </div>
            )}
          </div>

          <div className="card">
            <h2 className="card-title">视频预处理设置</h2>
            <div className="form-group">
              <label className="form-label">预处理模式</label>
              <select
                className="form-select"
                value={preprocessing.mode}
                onChange={(e) =>
                  setPreprocessing({
                    mode: e.target.value as 'token_budget' | 'fps',
                    ...(e.target.value === 'token_budget'
                      ? { max_video_tokens: 200000, min_frames: 16 }
                      : { fps: 2 }),
                  })
                }
              >
                <option value="token_budget">Token 预算模式（推荐）</option>
                <option value="fps">FPS 采样模式</option>
              </select>
            </div>
            {preprocessing.mode === 'token_budget' ? (
              <div className="form-row">
                <div className="form-group">
                  <label className="form-label">最大 Token 数</label>
                  <input
                    className="form-input"
                    type="number"
                    value={preprocessing.max_video_tokens ?? 200000}
                    onChange={(e) =>
                      setPreprocessing({ ...preprocessing, max_video_tokens: Number(e.target.value) })
                    }
                  />
                </div>
                <div className="form-group">
                  <label className="form-label">最少帧数</label>
                  <input
                    className="form-input"
                    type="number"
                    value={preprocessing.min_frames ?? 16}
                    onChange={(e) =>
                      setPreprocessing({ ...preprocessing, min_frames: Number(e.target.value) })
                    }
                  />
                </div>
              </div>
            ) : (
              <div className="form-group">
                <label className="form-label">采样 FPS（0.2–5.0）</label>
                <input
                  className="form-input"
                  type="number"
                  step="0.1"
                  min="0.2"
                  max="5"
                  value={preprocessing.fps ?? 2}
                  onChange={(e) => setPreprocessing({ ...preprocessing, fps: Number(e.target.value) })}
                />
              </div>
            )}
          </div>

          <div className="card">
            <div className="flex-between">
              <div>
                <strong>共 {preview.files.length} 个文件</strong>
                <span className="text-secondary text-sm" style={{ marginLeft: '12px' }}>
                  任务创建后将立即返回，后台自动执行
                </span>
              </div>
              <button
                className="btn btn-primary"
                onClick={handleSubmit}
                disabled={submitting || !confirmed}
              >
                {submitting ? '创建中…' : '开始分析'}
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
