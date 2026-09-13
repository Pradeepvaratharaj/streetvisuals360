import { useState } from 'react'
import LandingPage from './components/LandingPage'
import PlatformWorkspace from './components/PlatformWorkspace'
import './App.css'

function App() {
  const [workspaceOpen, setWorkspaceOpen] = useState(
    () => window.location.hash === '#platform',
  )

  const openWorkspace = () => {
    window.history.pushState(null, '', '#platform')
    setWorkspaceOpen(true)
    window.scrollTo({ top: 0 })
  }

  const closeWorkspace = () => {
    window.history.pushState(null, '', window.location.pathname)
    setWorkspaceOpen(false)
    window.scrollTo({ top: 0 })
  }

  return workspaceOpen ? (
    <PlatformWorkspace onExit={closeWorkspace} />
  ) : (
    <LandingPage onLaunch={openWorkspace} />
  )
}

export default App
