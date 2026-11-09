import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import LocalOwnerGate from './components/LocalOwnerGate.jsx'
import './styles/global.css'
import './styles/demo.css'

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <LocalOwnerGate><App /></LocalOwnerGate>
  </React.StrictMode>,
)
