import { useState, useEffect, useCallback, useRef } from 'react'
import api from '../api/client'
import { useToast } from '../context/ToastContext'

function timeAgo(ts) {
  if (!ts) return ''
  const seconds = Math.floor(Date.now() / 1000 - parseFloat(ts))
  if (seconds < 60) return `${seconds}s ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.floor(hours / 24)
  return `${days}d ago`
}

function Spinner({ size = 'sm' }) {
  const cls = size === 'sm' ? 'w-3.5 h-3.5' : 'w-5 h-5'
  return (
    <div className={`${cls} border-2 border-slate-200 border-t-blue-500 rounded-full animate-spin inline-block shrink-0`} />
  )
}

export default function UserGuides({ tenantId, focusGuideFile, onFocusGuideConsumed }) {
  const { success: toastSuccess, error: toastError, warn: toastWarn } = useToast()
  const [files, setFiles] = useState([])
  const [filesLoading, setFilesLoading] = useState(true)
  const [error, setError] = useState(null)
  const [uploading, setUploading] = useState(false)
  const fileInputRef = useRef(null)

  // Selected guide state
  const [selectedFile, setSelectedFile] = useState(null)
  const [content, setContent] = useState('')
  const [contentLoading, setContentLoading] = useState(false)
  const [isDirty, setIsDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [savedAt, setSavedAt] = useState(null)
  const [savingLabel, setSavingLabel] = useState(null) // 'saving' | 'saved' | null
  const debounceRef = useRef(null)

  // Suggestions state
  const [suggestions, setSuggestions] = useState([])
  const [suggestionsLoading, setSuggestionsLoading] = useState(false)

  // Delete confirm
  const [deleteConfirm, setDeleteConfirm] = useState(null)
  const [deleting, setDeleting] = useState(false)

  const loadFiles = useCallback(async () => {
    setFilesLoading(true)
    setError(null)
    try {
      const res = await api.get('/api/guides')
      setFiles(res.data.files || [])
    } catch (e) {
      setError(e.response?.data?.detail || e.message || 'Failed to load guides.')
    } finally {
      setFilesLoading(false)
    }
  }, [])

  useEffect(() => { loadFiles() }, [loadFiles])

  useEffect(() => {
    if (focusGuideFile) {
      handleSelectFile(focusGuideFile)
      if (typeof onFocusGuideConsumed === 'function') onFocusGuideConsumed()
    }
  }, [focusGuideFile])

  const loadGuideContent = async (filename) => {
    setContentLoading(true)
    setIsDirty(false)
    setSavedAt(null)
    setSavingLabel(null)
    setError(null)
    try {
      const res = await api.get(`/api/guides/${encodeURIComponent(filename)}`)
      setContent(res.data.content || '')
    } catch (e) {
      setError(e.response?.data?.detail || 'Failed to load guide content.')
    } finally {
      setContentLoading(false)
    }
  }

  const loadSuggestions = async (filename) => {
    setSuggestionsLoading(true)
    try {
      const res = await api.get(`/api/guides/${encodeURIComponent(filename)}/suggestions`)
      setSuggestions(res.data.suggestions || [])
    } catch {
      setSuggestions([])
    } finally {
      setSuggestionsLoading(false)
    }
  }

  const handleSelectFile = (filename) => {
    // Unsaved-changes guard
    if (isDirty && selectedFile && selectedFile !== filename) {
      const ok = window.confirm('You have unsaved changes. Switch guide anyway?')
      if (!ok) return
    }
    setSelectedFile(filename)
    loadGuideContent(filename)
    loadSuggestions(filename)
  }

  // Save content
  const saveContent = useCallback(async (filename, text) => {
    setSavingLabel('saving')
    setError(null)
    try {
      await api.put(`/api/guides/${encodeURIComponent(filename)}/content`, { content: text })
      setIsDirty(false)
      setSavedAt(Date.now())
      setSavingLabel('saved')
      toastSuccess('Guide saved')
      setTimeout(() => setSavingLabel(null), 2000)
    } catch (e) {
      const msg = e.response?.data?.detail || 'Failed to save guide.'
      setError(msg)
      toastError(msg)
      setSavingLabel(null)
    }
  }, [])

  const handleContentChange = (e) => {
    const val = e.target.value
    setContent(val)
    setIsDirty(true)
    setSavingLabel(null)
    clearTimeout(debounceRef.current)
    debounceRef.current = setTimeout(() => {
      if (selectedFile) saveContent(selectedFile, val)
    }, 3000)
  }

  const handleManualSave = () => {
    clearTimeout(debounceRef.current)
    if (selectedFile) saveContent(selectedFile, content)
  }

  // Upload
  const handleFileUpload = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    setUploading(true)
    setError(null)
    const formData = new FormData()
    formData.append('file', file)
    try {
      await api.post('/api/guides/upload', formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      })
      if (fileInputRef.current) fileInputRef.current.value = ''
      toastSuccess(`${file.name} uploaded successfully`)
      await loadFiles()
    } catch (e) {
      const msg = e.response?.data?.detail || e.message || 'Failed to upload guide.'
      setError(msg)
      toastError(msg)
    } finally {
      setUploading(false)
    }
  }

  // Delete
  const handleDeleteConfirm = async (filename) => {
    setDeleting(true)
    setError(null)
    try {
      await api.delete(`/api/guides/${encodeURIComponent(filename)}`)
      setDeleteConfirm(null)
      if (selectedFile === filename) {
        setSelectedFile(null)
        setContent('')
        setSuggestions([])
      }
      toastSuccess('Guide deleted')
      await loadFiles()
    } catch (e) {
      const msg = e.response?.data?.detail || 'Failed to delete guide.'
      setError(msg)
      toastError(msg)
    } finally {
      setDeleting(false)
    }
  }

  // Suggestion actions
  const handleSuggestionAction = async (suggestion, action) => {
    setError(null)
    try {
      await api.post(
        `/api/guides/${encodeURIComponent(selectedFile)}/suggestions/${suggestion.suggestion_id}`,
        { action, cluster_id: suggestion.cluster_id || null }
      )
      if (action === 'dismiss') {
        setSuggestions(prev => prev.filter(s => s.suggestion_id !== suggestion.suggestion_id))
      } else if (action === 'add') {
        // Refresh guide content and suggestions
        await loadGuideContent(selectedFile)
        await loadSuggestions(selectedFile)
      }
    } catch (e) {
      setError(e.response?.data?.detail || `Failed to ${action} suggestion.`)
    }
  }

  return (
    <div className="h-full flex overflow-hidden bg-slate-50">
      {/* Left sidebar: guide list */}
      <div className="w-60 xl:w-72 border-r border-slate-200 bg-white flex flex-col flex-shrink-0">
        {/* Sidebar header */}
        <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between flex-shrink-0">
          <h2 className="text-sm font-bold text-slate-800">User Guides</h2>
          <div>
            <input
              type="file"
              ref={fileInputRef}
              onChange={handleFileUpload}
              className="hidden"
              accept=".pdf,.doc,.docx,.txt,.md"
            />
            <button
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
              className="text-xs bg-blue-600 hover:bg-blue-700 text-white px-2.5 py-1 rounded-lg font-medium transition-colors disabled:opacity-50 flex items-center gap-1"
            >
              {uploading ? <><Spinner /> ...</> : '+ Upload'}
            </button>
          </div>
        </div>

        {/* Guide list */}
        <div className="flex-1 overflow-y-auto py-2">
          {filesLoading ? (
            <div className="space-y-1 px-3 pt-1">
              {[...Array(5)].map((_, i) => (
                <div key={i} className="h-9 bg-slate-100 rounded-lg animate-pulse" />
              ))}
            </div>
          ) : files.length === 0 ? (
            <div className="px-4 py-6 text-center">
              <p className="text-sm text-slate-400">No guides uploaded yet</p>
            </div>
          ) : (
            <div className="px-2 space-y-0.5">
              {files.map((file) => {
                const filename = typeof file === 'string' ? file : file.filename
                const isActive = selectedFile === filename
                const isDeletePending = deleteConfirm === filename

                return (
                  <div
                    key={filename}
                    className={`group flex items-center justify-between rounded-lg px-2.5 py-2 cursor-pointer transition-colors ${isActive ? 'bg-blue-50 border border-blue-200' : 'hover:bg-slate-50'}`}
                    onClick={() => handleSelectFile(filename)}
                  >
                    <span className={`text-xs font-medium truncate flex-1 mr-1 ${isActive ? 'text-blue-700' : 'text-slate-700'}`}>
                      📄 {filename}
                    </span>
                    {isDeletePending ? (
                      <div className="flex items-center gap-1">
                        <button
                          onClick={e => { e.stopPropagation(); handleDeleteConfirm(filename) }}
                          disabled={deleting}
                          className="text-[10px] text-red-600 hover:text-red-800 font-medium"
                        >
                          {deleting ? '...' : 'Yes'}
                        </button>
                        <button
                          onClick={e => { e.stopPropagation(); setDeleteConfirm(null) }}
                          className="text-[10px] text-slate-400 hover:text-slate-600"
                        >
                          No
                        </button>
                      </div>
                    ) : (
                      <button
                        onClick={e => { e.stopPropagation(); setDeleteConfirm(filename) }}
                        className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-500 transition-opacity text-xs px-1"
                        title="Delete guide"
                      >
                        🗑
                      </button>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Right main area */}
      <div className="flex-1 flex flex-col overflow-hidden min-w-0">
        {error && (
          <div className="bg-red-50 border-b border-red-200 text-red-700 text-sm px-5 py-2.5 flex-shrink-0">
            ⚠ {error}
          </div>
        )}

        {!selectedFile ? (
          <div className="flex-1 flex items-center justify-center">
            <p className="text-slate-400 text-sm">← Select a guide to edit</p>
          </div>
        ) : (
          <div className="flex-1 flex flex-col overflow-hidden">
            {/* Editor header */}
            <div className="bg-white border-b border-slate-200 px-5 py-3 flex items-center justify-between flex-shrink-0">
              <div>
                <span className="text-sm font-semibold text-slate-800">{selectedFile}</span>
                <span className="ml-3 text-xs text-slate-400">
                  {savingLabel === 'saving' ? (
                    <span className="flex items-center gap-1"><Spinner /> Saving...</span>
                  ) : savingLabel === 'saved' ? (
                    <span className="text-green-600">Saved ✓</span>
                  ) : isDirty ? (
                    <span className="text-amber-600">Unsaved changes</span>
                  ) : savedAt ? (
                    `Last saved: ${new Date(savedAt).toLocaleTimeString()}`
                  ) : null}
                </span>
              </div>
              <button
                onClick={handleManualSave}
                disabled={!isDirty || saving}
                className="text-xs bg-blue-600 hover:bg-blue-700 text-white px-3 py-1.5 rounded-lg font-medium transition-colors disabled:opacity-40"
              >
                Save
              </button>
            </div>

            {/* Editor + suggestions */}
            <div className="flex-1 overflow-y-auto flex flex-col">
              {/* Textarea */}
              <div className="flex-shrink-0" style={{ minHeight: '60%' }}>
                {contentLoading ? (
                  <div className="flex items-center justify-center h-48 text-slate-400 text-sm animate-pulse">
                    Loading guide...
                  </div>
                ) : (
                  <textarea
                    className="w-full h-full min-h-[360px] p-5 font-mono text-sm text-slate-800 leading-relaxed bg-white resize-none focus:outline-none border-0"
                    value={content}
                    onChange={handleContentChange}
                    spellCheck={false}
                    placeholder="Guide content..."
                  />
                )}
              </div>

              {/* Suggestions panel */}
              <div className="border-t border-slate-200 bg-slate-50 p-5 flex-shrink-0">
                <div className="flex items-center gap-2 mb-3">
                  <h3 className="text-xs font-bold text-slate-700">
                    Suggestions ({suggestions.length})
                  </h3>
                  {suggestionsLoading && <Spinner />}
                </div>

                {!suggestionsLoading && suggestions.length === 0 ? (
                  <p className="text-sm text-slate-400 italic">
                    ✓ Guide is up to date — no suggestions
                  </p>
                ) : (
                  <div className="space-y-3">
                    {suggestions.map(s => (
                      <div
                        key={s.suggestion_id}
                        className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm"
                      >
                        {/* Source + cluster */}
                        <div className="flex items-center gap-2 mb-2 flex-wrap">
                          <span className={`text-[11px] font-medium px-2 py-0.5 rounded ${s.source_type === 'slack' ? 'bg-blue-100 text-blue-700' : 'bg-green-100 text-green-700'}`}>
                            {s.source_type === 'slack' ? '💬 Slack' : '✅ ClickUp'}
                          </span>
                          {s.cluster_title && (
                            <span className="text-[11px] text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                              {s.cluster_title}
                            </span>
                          )}
                        </div>

                        <p className="text-sm text-slate-700 leading-relaxed mb-2">{s.summary}</p>

                        {s.guide_name && (
                          <p className="text-[11px] text-slate-400 mb-3">For guide: {s.guide_name}</p>
                        )}

                        <div className="flex gap-2">
                          <button
                            onClick={() => handleSuggestionAction(s, 'add')}
                            className="text-xs bg-blue-600 hover:bg-blue-700 text-white px-3 py-1 rounded-lg font-medium transition-colors"
                          >
                            Add to Guide
                          </button>
                          <button
                            onClick={() => handleSuggestionAction(s, 'dismiss')}
                            className="text-xs text-slate-500 hover:text-slate-700 border border-slate-200 hover:border-slate-300 hover:bg-slate-100 px-3 py-1 rounded-lg font-medium transition-colors"
                          >
                            Dismiss
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
