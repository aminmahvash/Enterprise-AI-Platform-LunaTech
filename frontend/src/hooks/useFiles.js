import { useCallback, useEffect, useRef, useState } from 'react'
import { askQuestion, deleteFile, listFiles, uploadFile } from '../services/api'
import { FILE_STATUS } from '../types'

export function useFiles() {
  const [files, setFiles] = useState([])
  const [selectedIds, setSelectedIds] = useState([])
  const [loading, setLoading] = useState(false)
  const pollRef = useRef(null)

  const refresh = useCallback(async () => {
    const data = await listFiles()
    setFiles(data.files || [])
  }, [])

  useEffect(() => {
    refresh().catch(() => {})
  }, [refresh])

  const hasProcessing = files.some((f) => f.status === FILE_STATUS.PROCESSING)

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
      if (pollRef.current) clearInterval(pollRef.current)
    }
  }, [hasProcessing, refresh])

  const upload = async (file) => {
    setLoading(true)
    try {
      const record = await uploadFile(file)
      await refresh()
      setSelectedIds([record.id])
      return record
    } finally {
      setLoading(false)
    }
  }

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

  return { files, selected, selectedIds, toggleSelected, selectAll, clearSelection, upload, remove, refresh, loading }
}
