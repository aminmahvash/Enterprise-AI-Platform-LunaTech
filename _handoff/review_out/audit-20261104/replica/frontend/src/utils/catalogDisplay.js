const searchText = value => String(value ?? '').replace(/ي/g, 'ی').replace(/ك/g, 'ک').replace(/\u200c/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase()

// Filtering is local to the explicitly loaded page; it never scans SQL.
export function filterCatalogPage(items, query = '', status = 'all') {
  const term = searchText(query)
  return items.filter(item => (status === 'all' || item.catalog_status === status) &&
    (!term || searchText(`${item.label} ${item.logical_name} ${item.source}`).includes(term)))
}
