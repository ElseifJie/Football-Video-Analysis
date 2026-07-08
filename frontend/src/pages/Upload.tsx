import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, getUploadJob, uploadVideos } from '../api/client';
import type { UploadJob } from '../api/types';
import { formatBytesGB, formatEta } from '../utils';

const POLL_INTERVAL_MS = 2_000;
const STORAGE_KEY = 'fva_active_upload';

// matchID derived from filename must stay in [A-Za-z0-9._-] to match the
// backend sanitize_match_id logic. Chinese / other chars get collapsed to
// '_' and can cause duplicate match_id collisions.
const VALID_MATCH_NAME_RE = /^[A-Za-z0-9._-]+$/;

function isValidMatchFilename(name: string): boolean {
  const dot = name.lastIndexOf('.');
  const base = dot > 0 ? name.slice(0, dot) : name;
  return base.length > 0 && VALID_MATCH_NAME_RE.test(base);
}

interface ActiveUpload {
  phase: 'A' | 'B';
  upload_id?: string;
  filenames: string[];
  sizes: number[];
  started_at: string;
}

interface SelectedFile {
  file: File;
  progress: number;
  status: 'pending' | 'uploading' | 'done' | 'error';
  error?: string;
}

type UploadStage = 'idle' | 'phaseA' | 'phaseB' | 'interrupted' | 'error';

const PHASE_LABELS: Record<string, string> = {
  VALIDATING: '校验中',
  SPLITTING: '视频分片中',
  TOS_UPLOADING: '上传到对象存储',
  DB_WRITING: '写入数据库',
  DONE: '完成',
};

export default function Upload() {
  const navigate = useNavigate();
  const [files, setFiles] = useState<SelectedFile[]>([]);
  const [stage, setStage] = useState<UploadStage>('idle');
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [job, setJob] = useState<UploadJob | null>(null);
  const [interruptedFiles, setInterruptedFiles] = useState<
    Array<{ name: string; size: number }>
  >([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // --- localStorage persistence ---
  const saveActive = useCallback((data: ActiveUpload) => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
  }, []);

  const clearActive = useCallback(() => {
    localStorage.removeItem(STORAGE_KEY);
  }, []);

  const readActive = useCallback((): ActiveUpload | null => {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      return raw ? (JSON.parse(raw) as ActiveUpload) : null;
    } catch {
      return null;
    }
  }, []);

  // --- Phase B polling ---
  const stopPolling = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const startPolling = useCallback(
    (uploadId: string) => {
      const poll = async () => {
        try {
          const data = await getUploadJob(uploadId);
          setJob(data);
          if (data.status === 'SUCCEEDED') {
            stopPolling();
            clearActive();
            navigate('/matches');
          } else if (data.status === 'FAILED') {
            stopPolling();
            clearActive();
            setStage('error');
            setError(data.error_message || '上传失败');
          }
        } catch (e) {
          // 404 = job expired or never existed
          if (e instanceof ApiError && e.status === 404) {
            stopPolling();
            clearActive();
            setStage('error');
            setError('上传会话已过期，请重新上传');
          }
          // Other errors (transient network) → silent, retry on next tick
        }
      };
      poll();
      pollRef.current = setInterval(poll, POLL_INTERVAL_MS);
    },
    [navigate, clearActive, stopPolling],
  );

  // --- Mount: resume from localStorage ---
  useEffect(() => {
    const active = readActive();
    if (!active) return;
    if (active.phase === 'B' && active.upload_id) {
      setStage('phaseB');
      startPolling(active.upload_id);
    } else {
      // Phase A was interrupted by refresh — XHR cannot resume
      setInterruptedFiles(
        active.filenames.map((name, i) => ({
          name,
          size: active.sizes[i] ?? 0,
        })),
      );
      setStage('interrupted');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // --- Cleanup on unmount ---
  useEffect(() => {
    return () => stopPolling();
  }, [stopPolling]);

  // --- File selection (Phase A form) ---
  const handleFileSelect = useCallback((selected: FileList | null) => {
    if (!selected) return;
    const newFiles: SelectedFile[] = [];
    let lastError: string | null = null;
    for (const f of Array.from(selected)) {
      const ext = f.name.toLowerCase().split('.').pop();
      if (ext !== 'mp4' && ext !== 'avi') {
        lastError = `不支持的文件格式: ${f.name}（仅支持 mp4/avi）`;
        continue;
      }
      if (!isValidMatchFilename(f.name)) {
        lastError = `文件名不合规: ${f.name}。文件名将作为比赛 matchID，仅支持英文字母、数字、下划线、短横线和点，不能包含中文或其它特殊字符，请修改文件名后重新上传。`;
        continue;
      }
      newFiles.push({ file: f, progress: 0, status: 'pending' });
    }
    if (lastError) {
      setError(lastError);
    } else if (newFiles.length > 0) {
      setError(null);
    }
    setFiles((prev) => [...prev, ...newFiles]);
  }, []);

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setDragOver(false);
      handleFileSelect(e.dataTransfer.files);
    },
    [handleFileSelect],
  );

  const removeFile = (index: number) => {
    setFiles((prev) => prev.filter((_, i) => i !== index));
  };

  const totalSize = files.reduce((sum, f) => sum + f.file.size, 0);

  // --- Upload start (Phase A → Phase B transition) ---
  const handleUpload = async () => {
    if (files.length === 0) {
      setError('请选择至少一个视频文件');
      return;
    }
    setError(null);
    setStage('phaseA');

    const rawFiles = files.map((f) => f.file);
    const filenames = rawFiles.map((f) => f.name);
    const sizes = rawFiles.map((f) => f.size);

    // Persist Phase A BEFORE starting XHR (refresh here → interrupted banner)
    saveActive({
      phase: 'A',
      filenames,
      sizes,
      started_at: new Date().toISOString(),
    });

    try {
      const resp = await uploadVideos(rawFiles, (loaded, total) => {
        const pct = Math.round((loaded / total) * 100);
        setFiles((prev) =>
          prev.map((f) => ({
            ...f,
            progress: pct,
            status: pct < 100 ? 'uploading' : 'done',
          })),
        );
      });

      // 202 received → switch to Phase B (server-side Celery processing)
      saveActive({
        phase: 'B',
        upload_id: resp.upload_id,
        filenames,
        sizes,
        started_at: new Date().toISOString(),
      });
      setStage('phaseB');
      startPolling(resp.upload_id);
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : '上传失败';
      clearActive();
      setError(msg);
      setStage('error');
      setFiles((prev) =>
        prev.map((f) => ({ ...f, status: 'error', error: msg })),
      );
    }
  };

  const handleReupload = () => {
    clearActive();
    setInterruptedFiles([]);
    setError(null);
    setFiles([]);
    setStage('idle');
  };

  const showForm = stage === 'idle' || stage === 'error' || stage === 'phaseA';
  const uploading = stage === 'phaseA';

  return (
    <div>
      {showForm && (
        <>
          <div className="card">
            <h2 className="card-title">视频上传</h2>

            <div className="form-group">
              <label className="form-label">视频文件</label>
              <div
                className={`upload-dropzone ${dragOver ? 'dropzone-active' : ''}`}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOver(true);
                }}
                onDragLeave={() => setDragOver(false)}
                onDrop={handleDrop}
                onClick={() => !uploading && inputRef.current?.click()}
                style={{
                  border: '2px dashed var(--color-border)',
                  borderRadius: 'var(--radius)',
                  padding: '32px 24px',
                  textAlign: 'center' as const,
                  cursor: uploading ? 'not-allowed' : 'pointer',
                  transition: 'border-color 0.15s',
                  background: dragOver ? 'var(--color-bg)' : 'transparent',
                  opacity: uploading ? 0.6 : 1,
                }}
              >
                <div className="text-secondary" style={{ fontSize: '14px' }}>
                  拖放视频文件到此处，或点击选择文件
                </div>
                <div
                  className="text-secondary text-sm"
                  style={{ marginTop: '4px' }}
                >
                  支持 MP4 / AVI 格式，单个文件超过 1.8GB 将自动分割
                </div>
                <div
                  className="text-secondary text-sm"
                  style={{ marginTop: '8px', lineHeight: 1.6 }}
                >
                  每个视频文件对应一场比赛，<strong>文件名将作为比赛 matchID</strong>。
                  文件名仅支持英文字母、数字、下划线、短横线和点，<strong>不能包含中文</strong>或其它特殊字符。
                </div>
                <input
                  ref={inputRef}
                  type="file"
                  multiple
                  accept=".mp4,.avi"
                  style={{ display: 'none' }}
                  onChange={(e) => handleFileSelect(e.target.files)}
                  disabled={uploading}
                />
              </div>
            </div>
          </div>

          {error && showForm && (
            <div className="alert alert-danger" style={{ marginTop: '12px' }}>
              {error}
            </div>
          )}

          {files.length > 0 && (
            <div className="card" style={{ marginTop: '16px' }}>
              <h2 className="card-title">
                已选文件 ({files.length})
                <span
                  className="text-secondary text-sm"
                  style={{ marginLeft: '12px' }}
                >
                  总大小: {formatBytesGB(totalSize)}
                </span>
              </h2>
              <table className="table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>文件名</th>
                    <th>大小</th>
                    <th>格式</th>
                    <th>进度</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {files.map((f, i) => (
                    <tr key={i}>
                      <td>{i + 1}</td>
                      <td className="mono">{f.file.name}</td>
                      <td>{formatBytesGB(f.file.size)}</td>
                      <td>
                        <span className="badge badge-p1">
                          {f.file.name.split('.').pop()?.toUpperCase()}
                        </span>
                      </td>
                      <td style={{ minWidth: '160px' }}>
                        {f.status === 'uploading' ? (
                          <div
                            className="flex items"
                            style={{ gap: '8px' }}
                          >
                            <div
                              className="progress-bar"
                              style={{ flex: 1 }}
                            >
                              <div
                                className="progress-bar-fill"
                                style={{ width: `${f.progress}%` }}
                              />
                            </div>
                            <span className="text-sm">{f.progress}%</span>
                          </div>
                        ) : f.status === 'done' ? (
                          <span
                            className="text-sm"
                            style={{
                              color: 'var(--color-success, #22c55e)',
                            }}
                          >
                            ✓ 已传输
                          </span>
                        ) : f.status === 'error' ? (
                          <span className="error-text">
                            {f.error || '失败'}
                          </span>
                        ) : (
                          <span className="text-secondary text-sm">
                            等待中
                          </span>
                        )}
                      </td>
                      <td>
                        {!uploading && (
                          <button
                            className="btn btn-sm btn-danger"
                            onClick={() => removeFile(i)}
                          >
                            移除
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <div className="flex-between mt-4">
                <div className="text-secondary text-sm">
                  {stage === 'phaseA'
                    ? '正在上传视频到服务器…'
                    : '文件名（去扩展名）将作为比赛 matchID，每个视频上传到独立 TOS 子文件夹'}
                </div>
                <div className="flex gap-2">
                  <button
                    className="btn"
                    onClick={() => setFiles([])}
                    disabled={uploading}
                  >
                    清空
                  </button>
                  <button
                    className="btn btn-primary"
                    onClick={handleUpload}
                    disabled={uploading || files.length === 0}
                  >
                    {uploading ? '上传中…' : '开始上传'}
                  </button>
                </div>
              </div>
            </div>
          )}
        </>
      )}

      {stage === 'phaseB' && job && (
        <div className="card">
          <h2 className="card-title">
            服务端处理中
            <span
              className="text-secondary text-sm"
              style={{ marginLeft: '12px' }}
            >
              {PHASE_LABELS[job.phase] || job.phase}
            </span>
          </h2>

          <div style={{ marginTop: '12px' }}>
            <div className="flex items-center" style={{ gap: '8px' }}>
              <div className="progress-bar" style={{ flex: 1 }}>
                <div
                  className="progress-bar-fill"
                  style={{ width: `${job.progress}%` }}
                />
              </div>
              <span className="text-sm">{job.progress}%</span>
            </div>
            <div className="flex-between" style={{ marginTop: '8px' }}>
              <span className="text-secondary text-sm">
                预计剩余 {formatEta(job.eta_seconds)}
              </span>
              <span className="text-secondary text-sm">
                {job.completed_files}/{job.total_files} 文件完成
              </span>
            </div>
          </div>

          <table className="table" style={{ marginTop: '16px' }}>
            <thead>
              <tr>
                <th>#</th>
                <th>文件名</th>
                <th>大小</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {job.files.map((f, i) => (
                <tr key={i}>
                  <td>{i + 1}</td>
                  <td className="mono">{f.name}</td>
                  <td>{formatBytesGB(f.size)}</td>
                  <td>
                    <span className="text-sm">
                      {f.status === 'SUCCEEDED'
                        ? '✓ 完成'
                        : f.status === 'FAILED'
                          ? '✗ 失败'
                          : f.status === 'PROCESSING'
                            ? '处理中'
                            : '等待中'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div
            className="text-secondary text-sm"
            style={{ marginTop: '12px' }}
          >
            服务端处理中（转码 / 分片 / 上传到对象存储），请勿关闭页面…
          </div>
        </div>
      )}

      {stage === 'phaseB' && !job && (
        <div className="card">
          <h2 className="card-title">服务端处理中</h2>
          <div className="progress-bar-indeterminate" style={{ marginTop: '12px' }} />
          <div
            className="text-secondary text-sm"
            style={{ marginTop: '8px' }}
          >
            正在连接服务端获取进度…
          </div>
        </div>
      )}

      {stage === 'interrupted' && (
        <div className="card">
          <div className="alert alert-warning">
            ⚠ 检测到上传被刷新中断。浏览器到服务器的传输已停止，请重新选择文件并上传。
          </div>
          {interruptedFiles.length > 0 && (
            <table className="table" style={{ marginTop: '16px' }}>
              <thead>
                <tr>
                  <th>#</th>
                  <th>文件名</th>
                  <th>大小</th>
                </tr>
              </thead>
              <tbody>
                {interruptedFiles.map((f, i) => (
                  <tr key={i}>
                    <td>{i + 1}</td>
                    <td className="mono">{f.name}</td>
                    <td>{formatBytesGB(f.size)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <button
            className="btn btn-primary"
            style={{ marginTop: '12px' }}
            onClick={handleReupload}
          >
            重新上传
          </button>
        </div>
      )}
    </div>
  );
}
