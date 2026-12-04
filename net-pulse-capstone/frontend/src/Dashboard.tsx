import { type FormEvent, useEffect, useRef, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Check,
  CircleHelp,
  Network,
  Plus,
  RefreshCw,
  Router,
  Search,
  Server,
  Wifi,
  X,
} from 'lucide-react'
import './Dashboard.css'

type Device = {
  device_id: number | string
  name: string
  device_type: 'router' | 'switch' | 'server'
  ip_address: string
  status: 'online' | 'offline'
}

type DeviceRegistration = {
  name: string
  device_type: Device['device_type']
  ip_address: string
  status: Device['status']
}

type LoadState = 'loading' | 'ready' | 'empty' | 'error'
type ResultState = 'loading' | 'ready' | 'empty' | 'error'

const IPV4_PATTERN = String.raw`^(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}$`

function registrationErrorMessage(payload: unknown, status: number) {
  if (typeof payload === 'object' && payload !== null && 'detail' in payload) {
    const detail = (payload as { detail?: unknown }).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((issue) => {
        if (typeof issue !== 'object' || issue === null || !('msg' in issue)) return []
        const message = (issue as { msg?: unknown }).msg
        if (typeof message !== 'string') return []
        const location = 'loc' in issue ? (issue as { loc?: unknown }).loc : undefined
        const field = Array.isArray(location) ? location[location.length - 1] : undefined
        const label = field === 'device_type'
          ? 'Device type'
          : field === 'ip_address'
            ? 'IP address'
            : field === 'name'
              ? 'Name'
              : undefined
        return [label ? `${label}: ${message}` : message]
      })
      if (messages.length > 0) return messages.join(' ')
    }
  }
  return `Registration failed (HTTP ${status}).`
}

function TypeIcon({ type }: { type: string }) {
  if (type === 'router') return <Router aria-hidden="true" size={17} />
  if (type === 'switch') return <Network aria-hidden="true" size={17} />
  if (type === 'server') return <Server aria-hidden="true" size={17} />
  return <CircleHelp aria-hidden="true" size={17} />
}

export default function Dashboard() {
  const [devices, setDevices] = useState<Device[]>([])
  const [visibleDevices, setVisibleDevices] = useState<Device[]>([])
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [resultState, setResultState] = useState<ResultState>('loading')
  const [refreshKey, setRefreshKey] = useState(0)
  const [refreshing, setRefreshing] = useState(false)
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null)
  const [errorMessage, setErrorMessage] = useState('')
  const [resultError, setResultError] = useState('')
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<'all' | Device['status']>('all')
  const [deviceTypeFilter, setDeviceTypeFilter] = useState<'all' | Device['device_type']>('all')
  const [registrationOpen, setRegistrationOpen] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [registrationError, setRegistrationError] = useState('')
  const [registrationSuccess, setRegistrationSuccess] = useState('')
  const registrationFormRef = useRef<HTMLFormElement>(null)
  const nameInputRef = useRef<HTMLInputElement>(null)
  const addDeviceButtonRef = useRef<HTMLButtonElement>(null)
  const registrationWasOpen = useRef(false)

  useEffect(() => {
    const controller = new AbortController()

    async function loadDevices() {
      try {
        const response = await fetch('/devices', { signal: controller.signal })
        if (!response.ok) throw new Error(`The API returned HTTP ${response.status}.`)
        const payload: unknown = await response.json()
        if (!Array.isArray(payload)) throw new Error('The API response was not a device list.')

        const records = payload as Device[]
        setDevices(records)
        setLoadState(records.length === 0 ? 'empty' : 'ready')
        setUpdatedAt(new Date())
        setErrorMessage('')
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setLoadState('error')
        setErrorMessage(error instanceof Error ? error.message : 'Could not load devices.')
      } finally {
        if (!controller.signal.aborted) setRefreshing(false)
      }
    }

    void loadDevices()
    return () => controller.abort()
  }, [refreshKey])

  useEffect(() => {
    const controller = new AbortController()

    async function loadFilteredDevices() {
      setResultState('loading')
      const params = new URLSearchParams()
      const searchTerm = search.trim()
      if (searchTerm) params.set('search', searchTerm)
      if (statusFilter !== 'all') params.set('status', statusFilter)
      if (deviceTypeFilter !== 'all') params.set('device_type', deviceTypeFilter)

      try {
        const query = params.toString()
        const response = await fetch(`/devices${query ? `?${query}` : ''}`, {
          signal: controller.signal,
        })
        if (!response.ok) throw new Error(`The API returned HTTP ${response.status}.`)
        const payload: unknown = await response.json()
        if (!Array.isArray(payload)) throw new Error('The API response was not a device list.')

        const records = payload as Device[]
        setVisibleDevices(records)
        setResultState(records.length === 0 ? 'empty' : 'ready')
        setResultError('')
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        setResultState('error')
        setResultError(error instanceof Error ? error.message : 'Could not load matching devices.')
      }
    }

    void loadFilteredDevices()
    return () => controller.abort()
  }, [search, statusFilter, deviceTypeFilter, refreshKey])

  useEffect(() => {
    if (registrationOpen) {
      registrationWasOpen.current = true
      nameInputRef.current?.focus()
    } else if (registrationWasOpen.current) {
      registrationWasOpen.current = false
      addDeviceButtonRef.current?.focus()
    }
  }, [registrationOpen])

  const onlineCount = devices.filter((device) => device.status === 'online').length
  const offlineCount = devices.filter((device) => device.status === 'offline').length
  const hasActiveFilters = Boolean(search.trim())
    || statusFilter !== 'all'
    || deviceTypeFilter !== 'all'
  const connectionLabel = loadState === 'error'
    ? 'API unavailable'
    : loadState === 'loading'
      ? 'Connecting to API'
      : 'API connected'

  function refreshInventory() {
    setRefreshing(true)
    if (devices.length === 0) setLoadState('loading')
    setRefreshKey((key) => key + 1)
  }

  function clearFilters() {
    setSearch('')
    setStatusFilter('all')
    setDeviceTypeFilter('all')
  }

  function openRegistration() {
    setRegistrationError('')
    setRegistrationSuccess('')
    setRegistrationOpen(true)
  }

  function closeRegistration() {
    if (submitting) return
    setRegistrationOpen(false)
    setRegistrationError('')
  }

  async function registerDevice(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const formData = new FormData(event.currentTarget)
    const name = String(formData.get('name') ?? '').trim()
    if (!name) {
      setRegistrationError('Enter a device name.')
      return
    }

    const payload: DeviceRegistration = {
      name,
      device_type: String(formData.get('device_type')) as Device['device_type'],
      ip_address: String(formData.get('ip_address') ?? '').trim(),
      status: String(formData.get('status')) as Device['status'],
    }
    setSubmitting(true)
    setRegistrationError('')

    try {
      const response = await fetch('/devices', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })

      if (!response.ok) {
        const errorPayload: unknown = await response.json().catch(() => null)
        setRegistrationError(registrationErrorMessage(errorPayload, response.status))
        return
      }

      const registered = await response.json() as Device
      setRegistrationSuccess(`${registered.name} was added to the inventory.`)
      registrationFormRef.current?.reset()
      setRegistrationOpen(false)
      refreshInventory()
    } catch {
      setRegistrationError('Could not reach the NetPulse API. Check the connection and try again.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#inventory" aria-label="NetPulse home">
          <span className="brand-mark"><Activity aria-hidden="true" size={19} /></span>
          <span className="brand-name">NetPulse</span>
        </a>
        <div className="topbar-right">
          <span className={`connection ${loadState === 'error' ? 'connection-error' : ''}`}>
            <span className="connection-dot" />{connectionLabel}
          </span>
          <span className="topbar-divider" aria-hidden="true" />
          <span className="workspace-label">NETWORK OPERATIONS</span>
        </div>
      </header>

      <main className="dashboard" id="inventory">
        <section className="page-heading" aria-labelledby="page-title">
          <div>
            <p className="eyebrow"><span /> LIVE INVENTORY</p>
            <h1 id="page-title">Device inventory</h1>
            <p className="page-description">A current view of registered network equipment.</p>
          </div>
          <div className="heading-actions">
            <div className="sync-copy" aria-live="polite">
              <span className="sync-label">LAST SYNC</span>
              <span className="sync-time">
                {updatedAt ? updatedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'Waiting'}
              </span>
            </div>
            <div className="heading-buttons">
              <button
                ref={addDeviceButtonRef}
                className="add-device-button"
                type="button"
                onClick={openRegistration}
              >
                <Plus aria-hidden="true" size={16} />
                <span>Add Device</span>
              </button>
              <button
                className="refresh-button"
                type="button"
                onClick={refreshInventory}
                disabled={refreshing || loadState === 'loading'}
                aria-label="Refresh device inventory"
                title="Refresh inventory"
              >
                <RefreshCw aria-hidden="true" size={16} className={refreshing ? 'spinning' : ''} />
                <span>Refresh</span>
              </button>
            </div>
          </div>
        </section>

        {registrationSuccess && (
          <p className="registration-success" role="status">
            <Check aria-hidden="true" size={17} />{registrationSuccess}
          </p>
        )}

        <section className="metrics" aria-label="Device summary">
          <article className="metric-card metric-total">
            <div className="metric-topline">
              <span className="metric-label">TOTAL DEVICES</span>
              <span className="metric-icon"><Network aria-hidden="true" size={18} /></span>
            </div>
            <p className="metric-value">{loadState === 'loading' ? '—' : devices.length}</p>
            <p className="metric-note">Registered in inventory</p>
          </article>
          <article className="metric-card">
            <div className="metric-topline">
              <span className="metric-label">ONLINE</span>
              <span className="metric-icon metric-icon-online"><Check aria-hidden="true" size={18} /></span>
            </div>
            <p className="metric-value">{loadState === 'loading' ? '—' : onlineCount}</p>
            <p className="metric-note">Reporting as available</p>
          </article>
          <article className="metric-card">
            <div className="metric-topline">
              <span className="metric-label">OFFLINE</span>
              <span className="metric-icon metric-icon-offline"><X aria-hidden="true" size={18} /></span>
            </div>
            <p className="metric-value">{loadState === 'loading' ? '—' : offlineCount}</p>
            <p className="metric-note">Currently unavailable</p>
          </article>
        </section>

        <section className="inventory-section" aria-labelledby="inventory-title">
          <div className="section-heading">
            <div>
              <h2 id="inventory-title">All devices</h2>
              <p>Inventory records from the NetPulse API</p>
            </div>
            <span className="record-count" aria-live="polite">
              {resultState === 'ready' ? `${visibleDevices.length} records` : resultState === 'empty' ? '0 records' : ' '}
            </span>
          </div>

          <div className="inventory-toolbar" role="group" aria-label="Search and filter devices">
            <label className="search-control">
              <Search aria-hidden="true" size={16} />
              <input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search name or IP address"
                aria-label="Search by device name or IP address"
              />
            </label>
            <label className="filter-control">
              <span>Status</span>
              <select
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value as typeof statusFilter)}
                aria-label="Filter by status"
              >
                <option value="all">All</option>
                <option value="online">Online</option>
                <option value="offline">Offline</option>
              </select>
            </label>
            <label className="filter-control">
              <span>Device type</span>
              <select
                value={deviceTypeFilter}
                onChange={(event) => setDeviceTypeFilter(event.target.value as typeof deviceTypeFilter)}
                aria-label="Filter by device type"
              >
                <option value="all">All</option>
                <option value="router">Router</option>
                <option value="switch">Switch</option>
                <option value="server">Server</option>
              </select>
            </label>
            <button
              className="clear-filters"
              type="button"
              onClick={clearFilters}
              disabled={!hasActiveFilters}
            >
              <X aria-hidden="true" size={15} />
              Clear filters
            </button>
          </div>

          {(loadState === 'loading' || (loadState === 'ready' && resultState === 'loading')) && <LoadingTable />}
          {loadState === 'error' && (
            <div className="state-panel" role="alert">
              <span className="state-icon state-icon-error"><AlertTriangle aria-hidden="true" size={21} /></span>
              <h3>Could not load devices</h3>
              <p>{errorMessage || 'Check that the API is running, then try again.'}</p>
              <button className="state-action" type="button" onClick={refreshInventory}>
                <RefreshCw aria-hidden="true" size={15} /> Try again
              </button>
            </div>
          )}
          {loadState === 'empty' && (
            <div className="state-panel">
              <span className="state-icon"><Wifi aria-hidden="true" size={21} /></span>
              <h3>No devices registered</h3>
              <p>Devices will appear here when they are added to the inventory.</p>
            </div>
          )}
          {loadState === 'ready' && resultState === 'error' && (
            <div className="state-panel" role="alert">
              <span className="state-icon state-icon-error"><AlertTriangle aria-hidden="true" size={21} /></span>
              <h3>Could not load matching devices</h3>
              <p>{resultError || 'Check that the API is running, then try again.'}</p>
              <button className="state-action" type="button" onClick={refreshInventory}>
                <RefreshCw aria-hidden="true" size={15} /> Try again
              </button>
            </div>
          )}
          {loadState === 'ready' && resultState === 'empty' && (
            <div className="state-panel">
              <span className="state-icon"><Search aria-hidden="true" size={21} /></span>
              <h3>No matching devices</h3>
              <p>Try a different search or clear the selected filters.</p>
            </div>
          )}
          {loadState === 'ready' && resultState === 'ready' && (
            <div className="table-scroll">
              <table className="device-table">
                <thead>
                  <tr><th scope="col">ID</th><th scope="col">DEVICE</th><th scope="col">TYPE</th><th scope="col">IP ADDRESS</th><th scope="col">STATUS</th></tr>
                </thead>
                <tbody>
                  {visibleDevices.map((device) => (
                    <tr key={String(device.device_id)}>
                      <td className="id-cell">{device.device_id}</td>
                      <td className="name-cell">{device.name}</td>
                      <td>
                        <span className="type-cell">
                          <span className="type-icon"><TypeIcon type={device.device_type} /></span>
                          <span>{device.device_type}</span>
                        </span>
                      </td>
                      <td className="ip-cell">{device.ip_address}</td>
                      <td>
                        <span className={`status-badge ${device.status === 'online' ? 'status-online' : 'status-offline'}`}>
                          <span className="status-dot" />{device.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <footer className="page-footer">
          <span><span className="footer-pulse" /> INVENTORY SERVICE</span>
          <span>{devices.length} {devices.length === 1 ? 'device' : 'devices'} tracked</span>
        </footer>
      </main>

      {registrationOpen && (
        <div
          className="registration-backdrop"
          onClick={(event) => {
            if (event.target === event.currentTarget) closeRegistration()
          }}
        >
          <section
            className="registration-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="registration-title"
            onKeyDown={(event) => {
              if (event.key === 'Escape') closeRegistration()
            }}
          >
            <div className="dialog-heading">
              <div>
                <p className="eyebrow"><span /> DEVICE REGISTRATION</p>
                <h2 id="registration-title">Add a device</h2>
              </div>
              <button
                className="dialog-close"
                type="button"
                onClick={closeRegistration}
                disabled={submitting}
                aria-label="Close registration form"
                title="Close"
              >
                <X aria-hidden="true" size={18} />
              </button>
            </div>
            <p className="dialog-description">Enter the device details to add it to inventory.</p>

            {registrationError && (
              <div className="registration-error" role="alert">
                <AlertTriangle aria-hidden="true" size={17} />
                <span>{registrationError}</span>
              </div>
            )}

            <form ref={registrationFormRef} className="registration-form" onSubmit={registerDevice}>
              <label className="form-field">
                <span>Device name <b aria-hidden="true">*</b></span>
                <input
                  ref={nameInputRef}
                  name="name"
                  type="text"
                  minLength={1}
                  maxLength={100}
                  autoComplete="off"
                  placeholder="e.g. Core router"
                  required
                />
              </label>
              <label className="form-field">
                <span>Device type <b aria-hidden="true">*</b></span>
                <select name="device_type" defaultValue="" required>
                  <option value="" disabled>Select a device type</option>
                  <option value="router">Router</option>
                  <option value="switch">Switch</option>
                  <option value="server">Server</option>
                </select>
              </label>
              <label className="form-field">
                <span>IPv4 address <b aria-hidden="true">*</b></span>
                <input
                  name="ip_address"
                  type="text"
                  inputMode="decimal"
                  autoComplete="off"
                  maxLength={15}
                  pattern={IPV4_PATTERN}
                  title="Enter a valid IPv4 address, such as 192.168.1.1"
                  placeholder="192.168.1.1"
                  required
                />
              </label>
              <label className="form-field">
                <span>Initial status</span>
                <select name="status" defaultValue="online">
                  <option value="online">Online</option>
                  <option value="offline">Offline</option>
                </select>
              </label>
              <div className="dialog-actions">
                <button
                  className="cancel-button"
                  type="button"
                  onClick={closeRegistration}
                  disabled={submitting}
                >
                  Cancel
                </button>
                <button className="submit-button" type="submit" disabled={submitting}>
                  {submitting && <RefreshCw aria-hidden="true" size={15} className="spinning" />}
                  {submitting ? 'Registering...' : 'Register device'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  )
}

function LoadingTable() {
  return (
    <div className="loading-state" aria-label="Loading devices" aria-busy="true">
      <div className="loading-heading"><span /><span /><span /><span /><span /></div>
      {[0, 1, 2, 3].map((row) => (
        <div className="loading-row" key={row}><span /><span /><span /><span /><span /></div>
      ))}
    </div>
  )
}
