import React from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import App from './modules/App'
import { AppDialogs } from './components/core/AppDialogs'

const root = createRoot(document.getElementById('root')!)
root.render(
  <React.StrictMode>
    <App />
    <AppDialogs />
  </React.StrictMode>
)
