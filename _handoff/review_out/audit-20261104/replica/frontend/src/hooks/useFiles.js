import { useCallback, useEffect, useRef, useState } from 'react'
import { deleteFile, listFiles, uploadFileWithProgress } from '../services/api'
import { FILE_STATUS } from '../types'

export function useFiles() {
  const [files, setFiles] = useState([])
  const [selectedIds, setSelectedIds] = useState([])
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [authError, setAuthError] = useState(null)
  // Real per-upload network progress keyed by a client upload id.
  const [uploads, setUploads] = useState([])
  const pollRef = useRef(null)

  const refresh = useCallback(async () => {
    try {
      const data = await listFiles()
      setFiles(data.files || [])
      setLoadError('')
      setAuthError(null)
    } catch (error) {
      if (error.status === 401 || error.status === 403) {
        setFiles([])
        setSelectedIds([])
        setAuthError(error)
      }
      throw error
    }
  }, [])

  useEffect(() => {
    refresh().catch((e) => setLoadError(e.message || String(e)))
  }, [refresh])

  const hasProcessing = files.some(
    (f) => f.status === FILE_STATUS.PROCESSING || f.status === FILE_STATUS.UPLOADED,
  )

  useEffect(() => {
    if (hasProcessing) {
      if (!pollRef.current) {
        pollRef.current = setInterval(() => {
          refresh().catch(() => {})
        }, 2000)
      }
    } else if (pollRef.current) {
      clearInterval(pollRef.current)
      pollRef.current = null
    }
    return () => {
      if (pollRef.current) {
        clearInterval(pollRef.current)
        pollRef.current = null
      }
    }
  }, [hasProcessing, refresh])

  const upload = async (file) => {
    const uploadId = crypto.randomUUID()
    setLoading(true)
    setUploads((prev) => [
      ...prev,
      { id: uploadId, name: file?.name || 'فایل', percent: 0, loaded: 0, total: file?.size || 0, stage: 'uploading', error: '' },
    ])
    try {
      const record = await uploadFileWithProgress(file, ({ loaded, total, percent }) => {
        setUploads((prev) => prev.map((u) => (
          u.id === uploadId ? { ...u, loaded, total: total || u.total, percent } : u
        )))
      })
      // Network upload finished; server-side parse/index now owns the state.
      // Keep the row visible as "processing" until the file list confirms it.
      setUploads((prev) => prev.map((u) => (
        u.id === uploadId ? { ...u, percent: 100, stage: 'processing' } : u
      )))
      await refresh()
      if (record && record.id) setSelectedIds((cur) => (cur.includes(record.id) ? cur : [...cur, record.id]))
      // Drop the transient row once the file appears (or after a grace delay).
      setTimeout(() => {
        setUploads((prev) => prev.filter((u) => u.id !== uploadId))
      }, 4000)
      return record
    } catch (e) {
      setUploads((prev) => prev.map((u) => (
        u.id === uploadId ? { ...u, stage: 'failed', error: e.message || String(e) } : u
      )))
      throw e
    } finally {
      setLoading(false)
    }
  }

  const dismissUpload = (id) => setUploads((prev) => prev.filter((u) => u.id !== id))

  const remove = async (id) => {
    await deleteFile(id)
    await refresh()
    setSelectedIds((current) => current.filter((selectedId) => selectedId !== id))
  }

  const toggleSelected = (id) => setSelectedIds((current) => (
    current.includes(id) ? current.filter((selectedId) => selectedId !== id) : [...current, id]
  ))
  const selectAll = () => setSelectedIds(files.filter((file) => file.status === FILE_STATUS.READY).map((file) => file.id))
  const clearSelection = () => setSelectedIds([])
  const selected = files.filter((file) => selectedIds.includes(file.id))

  return { files, selected, selectedIds, toggleSelected, selectAll, clearSelection, upload, uploads, dismissUpload, remove, refresh, loading, loadError, authError }
}
