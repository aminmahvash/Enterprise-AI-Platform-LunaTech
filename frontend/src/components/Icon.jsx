const paths = {
  brand: 'M3 6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-1-2z M8 10h8 M8 13h5',
  panel: 'M4 5h16v14H4z M15 5v14 M17 9h1 M17 12h1',
  plus: 'M12 5v14 M5 12h14',
  close: 'm6 6 12 12 M18 6 6 18',
  send: 'M12 19V5 m-6 6 6-6 6 6',
  stop: 'M7 7h10v10H7z',
  arrow: 'M19 12H5m6-6-6 6 6 6',
  down: 'M12 5v14m-6-6 6 6 6-6',
  chevron: 'm7 9 5 5 5-5',
  copy: 'M8 8h11v12H8z M5 16V4h11',
  download: 'M12 3v12m-4-4 4 4 4-4 M5 16v4h14v-4',
  table: 'M4 5h16v14H4z M4 10h16 M4 14h16 M11 10v9',
  flow: 'M3 5h5v5H3z M16 14h5v5h-5z M8 7h7a3 3 0 0 1 3 3v4',
  meter: 'M5 19V9 M12 19V4 M19 19v-7',
  book: 'M12 6c-3-2-6-2-9-1v13c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1z M12 6v13',
  model: 'M7 7h10v10H7z M10 10h4v4h-4z M9 4v3 M15 4v3 M9 17v3 M15 17v3 M4 9h3 M4 15h3 M17 9h3 M17 15h3',
  calendar: 'M4 6h16v14H4z M4 10h16 M8 3v5 M16 3v5',
  file: 'M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h6',
  image: 'M4 5h16v14H4z M4 16l5-5 4 4 3-3 4 4 M15 8h1',
  info: 'M12 10v6 M12 7h.01 M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  alert: 'M12 4 3 20h18z M12 9v5 M12 17h.01',
  refresh: 'M20 5v5h-5 M20 10a8 8 0 1 0-2 8',
  check: 'm5 12 4 4L19 6',
}

export default function Icon({ name, size = 20 }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
    <path d={paths[name]} />
  </svg>
}
