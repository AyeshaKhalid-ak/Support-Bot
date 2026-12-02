import { useState, useEffect } from 'react'
import Layout       from '../components/Layout'
import SlackFeed    from '../components/SlackFeed'
import SentinelPanel from '../components/SentinelPanel'
import ClickUpBoard from '../components/ClickUpBoard'
import BotControl   from '../components/BotControl'
import UserGuides   from '../components/UserGuides'
import OperationsHub from '../components/OperationsHub'
import { useAuth }  from '../context/AuthContext'
import api          from '../api/client'

export default function Dashboard() {
  const { activeTenantId } = useAuth()
  const [channels, setChannels] = useState([])
  const [activeTab, setActiveTab] = useState(null)
  const [mountedTabs, setMountedTabs] = useState(new Set())
  const [hubActionCluster, setHubActionCluster] = useState(null)
  // Cross-tab deep-link: { messageId?, taskId?, guideFile? }
  const [focusItem, setFocusItem] = useState(null)

  // Load this tenant's monitored channels to build the tab list
  useEffect(() => {
    if (!activeTenantId) return
    api.get(`/api/slack/channels?tenant_id=${activeTenantId}`)
      .then(r => {
        const chs = r.data.channels || []
        setChannels(chs)
        setActiveTab('hub')
      })
      .catch(() => setActiveTab('hub'))
  }, [activeTenantId])

  // Mount a tab only when first visited — prevents off-screen components from
  // firing API calls on initial load (BotControl, ClickUpBoard)
  useEffect(() => {
    if (activeTab) {
      setMountedTabs(prev => new Set([...prev, activeTab]))
    }
  }, [activeTab])

  // Build tabs: Operations Hub + Slack + ClickUp + Bot Control + Guides
  const tabs = [
    { id: 'hub',         label: '🌐 Operations Hub', type: 'hub' },
    { id: 'slack',       label: '💬 Slack',       type: 'slack' },
    { id: 'clickup',     label: '✅ ClickUp',     type: 'clickup' },
    { id: 'guides',      label: '📄 User Guides', type: 'guides' },
    { id: 'sentinel',    label: '🛰 Sentinel',    type: 'sentinel' },
    { id: 'bot-control', label: '⚙️ Bot Control', type: 'bot' },
  ]

  if (!activeTab) return (
    <Layout>
      <div className="h-full flex items-center justify-center text-gray-600 text-sm animate-pulse">
        Loading…
      </div>
    </Layout>
  )

  return (
    <Layout>
      <div className="h-full flex flex-col">

        {/* Tab bar */}
        <div className="bg-white border-b border-gray-200 flex items-end px-4 gap-0.5 overflow-x-auto flex-shrink-0">
          {tabs.map(tab => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`px-4 py-2.5 text-xs font-medium border-b-2 whitespace-nowrap transition-colors flex-shrink-0 ${
                activeTab === tab.id
                  ? 'text-blue-600 border-blue-500'
                  : 'text-gray-500 border-transparent hover:text-gray-600'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* Panel content — tabs mount on first visit, then stay mounted but hidden */}
        <div className="flex-1 overflow-hidden">
          {tabs.map(tab => (
            mountedTabs.has(tab.id) && (
            <div
              key={tab.id}
              className={`h-full ${activeTab === tab.id ? 'block' : 'hidden'}`}
            >
              {tab.type === 'hub' && (
                <OperationsHub
                  tenantId={activeTenantId}
                  onAction={(cluster, actionType) => {
                    setHubActionCluster(cluster)
                    setActiveTab(actionType === 'draft_reply' ? 'slack' : 'clickup')
                  }}
                  onNavigate={(tab, options) => {
                    setFocusItem(options)
                    setActiveTab(tab)
                  }}
                />
              )}
              {tab.type === 'slack' && (
                <SlackFeed
                  channels={channels}
                  tenantId={activeTenantId}
                  focusCluster={hubActionCluster}
                  onFocusConsumed={() => setHubActionCluster(null)}
                  focusMessageId={focusItem?.messageId}
                  onFocusMessageConsumed={() => setFocusItem(null)}
                />
              )}
              {tab.type === 'clickup' && (
                <ClickUpBoard
                  tenantId={activeTenantId}
                  focusCluster={hubActionCluster}
                  onFocusConsumed={() => setHubActionCluster(null)}
                  focusTaskId={focusItem?.taskId}
                  onFocusTaskConsumed={() => setFocusItem(null)}
                />
              )}
              {tab.type === 'guides' && (
                <UserGuides
                  tenantId={activeTenantId}
                  focusGuideFile={focusItem?.guideFile}
                  onFocusGuideConsumed={() => setFocusItem(null)}
                />
              )}
              {tab.type === 'sentinel' && (
                <SentinelPanel />
              )}
              {tab.type === 'bot' && (
                <BotControl tenantId={activeTenantId} />
              )}
            </div>
            )
          ))}
        </div>
      </div>
    </Layout>
  )
}
