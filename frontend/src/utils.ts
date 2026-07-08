import type { FileStatus, TaskStatus } from './api/types';

export function formatDateTime(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

/** 格式化为 YYYY-MM-DD HH:MM:SS（Asia/Shanghai 时区）。空值返回 —。 */
export function formatDateTimeDash(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  const datePart = d.toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' });
  const timePart = d.toLocaleTimeString('en-GB', { timeZone: 'Asia/Shanghai', hour12: false });
  return `${datePart} ${timePart}`;
}

/** 计算两个 ISO 时间之间的耗时，格式为 "X分钟X秒"（不足 1 分钟时为 "0分钟X秒"）。
 *  任一为空或结束早于开始时返回 —。 */
export function formatDurationMinutesSeconds(
  startIso: string | null,
  endIso: string | null,
): string {
  if (!startIso || !endIso) return '—';
  const ms = new Date(endIso).getTime() - new Date(startIso).getTime();
  if (ms < 0) return '—';
  const totalSec = Math.floor(ms / 1000);
  const m = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return `${m}分钟${sec}秒`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDuration(ms: number | null): string {
  if (ms === null || ms === undefined) return '—';
  const s = Math.floor(ms / 1000);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h}h ${m}m ${sec}s`;
  if (m > 0) return `${m}m ${sec}s`;
  return `${sec}s`;
}

export function formatTimeHHMMSS(ms: number | null): string {
  if (ms === null || ms === undefined) return '—';
  const totalSec = ms / 1000;
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = Math.floor(totalSec % 60);
  const milli = ms % 1000;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}.${String(milli).padStart(3, '0')}`;
}

const TASK_STATUS_META: Record<TaskStatus, { label: string; badge: string; dot: string }> = {
  PENDING: { label: '待处理', badge: 'badge-pending', dot: 'status-dot-pending' },
  DISCOVERING: { label: '发现中', badge: 'badge-processing', dot: 'status-dot-processing' },
  QUEUED: { label: '已排队', badge: 'badge-processing', dot: 'status-dot-processing' },
  PROCESSING: { label: '处理中', badge: 'badge-processing', dot: 'status-dot-processing' },
  AGGREGATING: { label: '汇总中', badge: 'badge-processing', dot: 'status-dot-processing' },
  SUCCEEDED: { label: '成功', badge: 'badge-success', dot: 'status-dot-success' },
  PARTIAL_FAILED: { label: '部分失败', badge: 'badge-warning', dot: 'status-dot-warning' },
  FAILED: { label: '失败', badge: 'badge-danger', dot: 'status-dot-danger' },
  CANCELLING: { label: '取消中', badge: 'badge-warning', dot: 'status-dot-warning' },
  CANCELLED: { label: '已取消', badge: 'badge-cancelled', dot: 'status-dot-cancelled' },
};

export function taskStatusMeta(status: TaskStatus) {
  return TASK_STATUS_META[status] || { label: status, badge: 'badge-pending', dot: 'status-dot-pending' };
}

const FILE_STATUS_META: Record<FileStatus, { label: string; badge: string }> = {
  PENDING: { label: '待处理', badge: 'badge-pending' },
  TRANSCODING: { label: '转码中', badge: 'badge-processing' },
  REGISTERING: { label: '注册中', badge: 'badge-processing' },
  PREPROCESSING: { label: '预处理中', badge: 'badge-processing' },
  ANALYZING: { label: '分析中', badge: 'badge-processing' },
  VALIDATING: { label: '校验中', badge: 'badge-processing' },
  SUCCEEDED: { label: '成功', badge: 'badge-success' },
  FAILED: { label: '失败', badge: 'badge-danger' },
  CANCELLED: { label: '已取消', badge: 'badge-cancelled' },
};

export function fileStatusMeta(status: FileStatus) {
  return FILE_STATUS_META[status] || { label: status, badge: 'badge-pending' };
}

export function isTerminalTask(status: TaskStatus): boolean {
  return ['SUCCEEDED', 'PARTIAL_FAILED', 'FAILED', 'CANCELLED'].includes(status);
}

/** 格式化 ETA 秒数为可读时长，如 "3分20秒" / "45秒" / "—". */
export function formatEta(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || seconds < 0) return '—';
  const s = Math.ceil(seconds);
  const m = Math.floor(s / 60);
  const sec = s % 60;
  if (m > 0) return `${m}分${sec}秒`;
  return `${sec}秒`;
}

/** 格式化字节数，支持 GB 量级（视频文件常见）. */
export function formatBytesGB(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}
