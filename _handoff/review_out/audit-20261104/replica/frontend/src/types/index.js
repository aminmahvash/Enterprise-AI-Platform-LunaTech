export const FILE_STATUS = {
  UPLOADED: 'uploaded',
  PROCESSING: 'processing',
  // "indexed" is the single ready/usable state in chat/RAG.
  READY: 'indexed',
  INDEXING_FAILED: 'indexing_failed',
  FAILED: 'failed',
}

/**
 * @typedef {Object} FileRecord
 * @property {string} id
 * @property {string} filename
 * @property {string} extension
 * @property {string} kind - 'text' | 'tabular'
 * @property {number} size
 * @property {string} status
 * @property {string} error
 * @property {string} created_at
 */

/**
 * @typedef {Object} ChatResponse
 * @property {string} answer
 * @property {string} kind - 'rag' | 'analytics'
 * @property {Array<Object>} sources
 * @property {{columns: string[], rows: Object[]}|null} table
 */
