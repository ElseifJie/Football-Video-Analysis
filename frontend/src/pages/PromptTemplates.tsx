import { useCallback, useEffect, useState } from 'react';
import {
  createPromptTemplate,
  deletePromptTemplate,
  listPromptTemplates,
  setDefaultPromptTemplate,
  updatePromptTemplate,
} from '../api/client';
import type { PromptTemplateOut } from '../api/types';
import { formatDateTime } from '../utils';

type EditorState =
  | { mode: 'closed' }
  | { mode: 'create' }
  | { mode: 'edit'; template: PromptTemplateOut; name: string; content: string };

export default function PromptTemplates() {
  const [templates, setTemplates] = useState<PromptTemplateOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editor, setEditor] = useState<EditorState>({ mode: 'closed' });
  const [name, setName] = useState('');
  const [content, setContent] = useState('');
  const [saving, setSaving] = useState(false);

  const fetchTemplates = useCallback(async () => {
    setLoading(true);
    try {
      const tpls = await listPromptTemplates();
      setTemplates(tpls);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchTemplates();
  }, [fetchTemplates]);

  const openCreate = () => {
    setEditor({ mode: 'create' });
    setName('');
    setContent('');
  };

  const openEdit = (t: PromptTemplateOut) => {
    setEditor({ mode: 'edit', template: t, name: t.name, content: t.content });
    setName(t.name);
    setContent(t.content);
  };

  const openDuplicate = (t: PromptTemplateOut) => {
    setEditor({ mode: 'create' });
    setName(`${t.name} (副本)`);
    setContent(t.content);
  };

  const handleSave = async () => {
    if (!name.trim() || !content.trim()) {
      setError('名称和内容不能为空');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      if (editor.mode === 'create') {
        await createPromptTemplate({ name: name.trim(), content: content.trim() });
      } else if (editor.mode === 'edit') {
        await updatePromptTemplate(editor.template.id, {
          name: name.trim(),
          content: content.trim(),
          version: editor.template.version,
        });
      }
      setEditor({ mode: 'closed' });
      fetchTemplates();
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (t: PromptTemplateOut) => {
    if (t.is_default) {
      setError('不能删除默认模板，请先设置其他模板为默认');
      return;
    }
    if (!confirm(`确认删除模板 "${t.name}"？`)) return;
    try {
      await deletePromptTemplate(t.id);
      fetchTemplates();
    } catch (e) {
      setError(e instanceof Error ? e.message : '删除失败');
    }
  };

  const handleSetDefault = async (t: PromptTemplateOut) => {
    try {
      await setDefaultPromptTemplate(t.id);
      fetchTemplates();
    } catch (e) {
      setError(e instanceof Error ? e.message : '设置失败');
    }
  };

  return (
    <div>
      {error && <div className="alert alert-danger">{error}</div>}

      <div className="card">
        <div className="flex-between mb-4">
          <h2 className="card-title" style={{ margin: 0, border: 'none', padding: 0 }}>
            提示词模板
          </h2>
          <button className="btn btn-primary btn-sm" onClick={openCreate}>
            新建模板
          </button>
        </div>
        {loading ? (
          <div className="loading">加载中…</div>
        ) : templates.length === 0 ? (
          <div className="empty-state">暂无模板</div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>名称</th>
                <th>默认</th>
                <th>更新时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {templates.map((t) => (
                <tr key={t.id}>
                  <td><strong>{t.name}</strong></td>
                  <td>{t.is_default && <span className="badge badge-success">默认</span>}</td>
                  <td className="text-sm text-secondary">{formatDateTime(t.updated_at)}</td>
                  <td>
                    <div className="flex gap-2">
                      <button className="btn btn-sm" onClick={() => openEdit(t)}>编辑</button>
                      <button className="btn btn-sm" onClick={() => openDuplicate(t)}>复制</button>
                      {!t.is_default && (
                        <button className="btn btn-sm" onClick={() => handleSetDefault(t)}>设为默认</button>
                      )}
                      <button className="btn btn-danger btn-sm" onClick={() => handleDelete(t)}>删除</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {editor.mode !== 'closed' && (
        <div className="card">
          <h2 className="card-title">
            {editor.mode === 'create' ? '新建模板' : `编辑模板: ${editor.template.name}`}
          </h2>
          <div className="form-group">
            <label className="form-label">模板名称</label>
            <input
              className="form-input"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="如：默认模板、战术分析模板"
            />
          </div>
          <div className="form-group">
            <label className="form-label">模板内容</label>
            <textarea
              className="form-textarea"
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="输入提示词内容…"
              style={{ minHeight: '300px' }}
            />
          </div>
          <div className="flex gap-2">
            <button className="btn btn-primary" onClick={handleSave} disabled={saving}>
              {saving ? '保存中…' : '保存'}
            </button>
            <button className="btn" onClick={() => setEditor({ mode: 'closed' })}>
              取消
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
