/**
 * What the signed-in user may do in this agent, for hiding and locking parts of the screen. It only
 * decorates the UI: the agent's backend refuses what the user may not do, whatever is on screen.
 *
 * The answer lives in memory (React state) and nowhere else, so it cannot be edited in the browser.
 * The kit has no idea how to sign a request: the agent passes `load`, which fetches `GET /api/access/`
 * the way the rest of its app calls its API.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type AnchorHTMLAttributes,
  type ReactNode,
} from 'react'

/** A temporary grant: the permission for a time window and a number of uses. */
export interface Grant {
  id: string
  /** Seconds since 1970. */
  expires_at: number
  uses_left: number
}

/** The answer of `GET /api/access/`, which is the access service's own answer. */
export interface AccessAnswer {
  user: { id: string; username: string; display_name: string }
  company: { id: string; slug: string; name: string }
  role: { id: string | null; name: string }
  is_company_admin: boolean
  /** Codes the user holds. */
  permissions: string[]
  /** Codes the user does not hold but may ask their company admin for. */
  requestable: string[]
  /** Approved temporary grants, by code. The action spends one use. */
  grants: Record<string, Grant>
  expires_at: number
  /** The company's features in effect (absent from an agent older than features). */
  features?: string[]
  /** The company's value of each setting, such as `{ planner: 'talbros' }`. */
  settings?: Record<string, string>
}

interface AccessContextValue {
  answer: AccessAnswer | null
  /** True until the first answer (or failure) arrives. */
  loading: boolean
  /** The last failure to load, cleared by the next success. The previous answer is kept meanwhile. */
  error: Error | null
  refresh: () => Promise<void>
  dashboardUrl: string
  agent: string
}

const AccessContext = createContext<AccessContextValue | null>(null)

/** Coming back to the tab asks again, but no more often than this. */
const FOCUS_THROTTLE_MS = 5000

export function AccessProvider({
  load,
  dashboardUrl,
  agent,
  children,
}: {
  /** Fetches `GET /api/access/` with the user's token. */
  load: () => Promise<AccessAnswer>
  /** Where people ask for access, e.g. https://app.loopinai.co */
  dashboardUrl: string
  /** This agent's key, e.g. planbot. */
  agent: string
  children: ReactNode
}) {
  const [answer, setAnswer] = useState<AccessAnswer | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<Error | null>(null)
  // `load` is usually an inline arrow, new on every render: reading it through a ref keeps it out of the effects.
  const loadRef = useRef(load)
  loadRef.current = load
  const lastLoad = useRef(0)
  const newest = useRef(0) // only the newest request may set state

  const refresh = useCallback(async () => {
    const mine = ++newest.current
    lastLoad.current = Date.now()
    try {
      const next = await loadRef.current()
      if (mine !== newest.current) return
      setAnswer(next)
      setError(null)
    } catch (e) {
      if (mine === newest.current) setError(e instanceof Error ? e : new Error(String(e)))
    } finally {
      if (mine === newest.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  // A person who asked for access in the dashboard comes back to this tab: show what was approved.
  useEffect(() => {
    const onReturn = () => {
      if (document.visibilityState === 'visible' && Date.now() - lastLoad.current > FOCUS_THROTTLE_MS) void refresh()
    }
    window.addEventListener('focus', onReturn)
    document.addEventListener('visibilitychange', onReturn)
    return () => {
      window.removeEventListener('focus', onReturn)
      document.removeEventListener('visibilitychange', onReturn)
    }
  }, [refresh])

  // When the earliest grant runs out, ask again so the screen locks. Never more often than every few seconds,
  // in case this computer's clock is ahead of the server's.
  useEffect(() => {
    const expiries = Object.values(answer?.grants ?? {}).map((grant) => grant.expires_at)
    if (!expiries.length) return
    const wait = Math.max(Math.min(...expiries) * 1000 - Date.now() + 1000, FOCUS_THROTTLE_MS)
    const timer = setTimeout(() => void refresh(), wait)
    return () => clearTimeout(timer)
  }, [answer, refresh])

  return (
    <AccessContext.Provider value={{ answer, loading, error, refresh, dashboardUrl, agent }}>
      {children}
    </AccessContext.Provider>
  )
}

const requestPage = (dashboardUrl: string, agent: string, code: string) =>
  `${dashboardUrl.replace(/\/$/, '')}/requests/new?agent=${encodeURIComponent(agent)}&permission=${encodeURIComponent(code)}`

export function usePermissions() {
  const ctx = useContext(AccessContext)
  if (!ctx) throw new Error('usePermissions must be used inside <AccessProvider>')
  const { answer, dashboardUrl, agent, ...rest } = ctx
  return {
    ...rest,
    answer,
    /** True if the user holds the permission or has a temporary grant for it (the action then spends a use). */
    can: (code: string) => !!answer && (answer.permissions.includes(code) || code in answer.grants),
    /** True if the user's company has the feature in effect. */
    hasFeature: (key: string) => !!answer?.features?.includes(key),
    /** The company's value of a setting, or undefined before the answer has loaded. */
    setting: (key: string): string | undefined => answer?.settings?.[key],
    /** The temporary grant for the code, to show how much access is left (see `describeGrant`), or null. */
    grant: (code: string): Grant | null => answer?.grants[code] ?? null,
    /** The dashboard page to ask for the permission, or null if the user cannot ask for it. */
    requestUrl: (code: string): string | null => (answer?.requestable.includes(code) ? requestPage(dashboardUrl, agent, code) : null),
    /** For the JSON body of a failed API call: if it is this kit's `permission_denied` refusal, the permission that was
     *  missing and the page to ask for it (null if it cannot be asked for), for a message such as "Ask for access". Else null. */
    denied: (body: unknown): { permission: string; requestUrl: string | null } | null => {
      const refusal = body as { code?: unknown; permission?: unknown; requestable?: unknown } | null
      if (refusal?.code !== 'permission_denied' || typeof refusal.permission !== 'string') return null
      return { permission: refusal.permission, requestUrl: refusal.requestable === true ? requestPage(dashboardUrl, agent, refusal.permission) : null }
    },
  }
}

/** Shows `children` if the user can do all of `permission`, else `fallback`. Shows nothing until the answer has loaded. */
export function Can({
  permission,
  fallback = null,
  children,
}: {
  permission: string | string[]
  fallback?: ReactNode
  children: ReactNode
}) {
  const { can, loading } = usePermissions()
  if (loading) return null
  return <>{[permission].flat().every((code) => can(code)) ? children : fallback}</>
}

/** Shows `children` if the user's company has every one of `feature`, else `fallback`. Shows nothing until the answer has
 *  loaded. */
export function Feature({
  feature,
  fallback = null,
  children,
}: {
  feature: string | string[]
  fallback?: ReactNode
  children: ReactNode
}) {
  const { hasFeature, loading } = usePermissions()
  if (loading) return null
  return <>{[feature].flat().every((key) => hasFeature(key)) ? children : fallback}</>
}

/** A link to the dashboard page to ask for `permission`. Shows nothing if the user cannot ask for it. */
export function RequestAccess({
  permission,
  children = 'Request access',
  ...rest
}: { permission: string; children?: ReactNode } & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href'>) {
  const href = usePermissions().requestUrl(permission)
  return href ? (
    <a {...rest} href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ) : null
}

/** How a grant reads on screen, for example "Temporary access · 3 uses left · until 6:00 pm". */
export function describeGrant(grant: Grant, now = new Date()): string {
  const until = new Date(grant.expires_at * 1000)
  const time = { hour: 'numeric', minute: '2-digit' } as const
  const when = until.toDateString() === now.toDateString() ? until.toLocaleTimeString([], time) : until.toLocaleString([], { day: 'numeric', month: 'short', ...time })
  return `Temporary access · ${grant.uses_left} use${grant.uses_left === 1 ? '' : 's'} left · until ${when}`
}

/** `loading` until the first answer; `allowed` (the user holds it); `grant` (it works through a temporary grant);
 *  `requestable` (locked, but the user may ask for it); `denied` (no way to get it from here). */
export type GateState = 'loading' | 'allowed' | 'grant' | 'requestable' | 'denied'

/** Everything a button or page needs to show one permission, with no styling: lock it, label it, or link to the
 *  request page. The agent draws it in its own look. */
export function useGate(code: string) {
  const { answer, loading, grant, requestUrl } = usePermissions()
  const held = !!answer?.permissions.includes(code)
  const temporary = held ? null : grant(code)
  const url = held || temporary ? null : requestUrl(code)
  const state: GateState = loading ? 'loading' : held ? 'allowed' : temporary ? 'grant' : url ? 'requestable' : 'denied'
  return { state, grant: temporary, grantLabel: temporary && describeGrant(temporary), requestUrl: url }
}

/**
 * One action drawn by what the user may do, with the behaviour in the kit and the look in the agent:
 * as it is (`allowed`); with a popover on hover or keyboard focus telling how much temporary access is left
 * (`grant`); locked in place, with a popover that explains and links to the request page (`requestable`); or
 * not at all.
 *
 * Nothing moves: the action keeps its own place and size, and the popover floats under it. Pass classes for the
 * popover, the link and the note; with none they are unstyled.
 */
export function Gate({
  permission,
  children,
  message = 'You need permission for this. Ask your company admin.',
  linkText = 'Request access',
  align = 'center',
  popoverClassName,
  linkClassName,
}: {
  permission: string
  children: ReactNode
  message?: ReactNode
  linkText?: ReactNode
  /** Which edge of the action the popover lines up with, so one near the screen edge stays on screen. */
  align?: 'start' | 'center' | 'end'
  popoverClassName?: string
  linkClassName?: string
}) {
  const { state, grantLabel, requestUrl } = useGate(permission)
  const [open, setOpen] = useState(false)
  const popoverId = useId()
  if (state === 'allowed') return <>{children}</>
  if (state !== 'grant' && state !== 'requestable') return null
  const locked = state === 'requestable'
  const side = align === 'start' ? { left: 0 } : align === 'end' ? { right: 0 } : { left: '50%', transform: 'translateX(-50%)' }
  return (
    <span
      style={{ position: 'relative', display: 'inline-flex' }}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOpen(false)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') setOpen(false)
      }}
    >
      {locked ? (
        <span tabIndex={0} aria-disabled="true" aria-describedby={popoverId} style={{ position: 'relative', display: 'inline-flex' }}>
          {/* A disabled fieldset disables every button inside it, for the keyboard too. */}
          <fieldset disabled style={{ margin: 0, border: 0, padding: 0, minWidth: 0, opacity: 0.5 }}>
            {children}
          </fieldset>
          {/* Disabled controls swallow pointer events in some browsers: this keeps the hover on the wrapper. */}
          <span aria-hidden="true" style={{ position: 'absolute', inset: 0 }} />
        </span>
      ) : (
        <span aria-describedby={popoverId} style={{ display: 'inline-flex' }}>
          {children}
        </span>
      )}
      {/* No gap between the action and the popover, so the pointer can travel to the link. */}
      <span id={popoverId} hidden={!open} style={{ position: 'absolute', top: '100%', zIndex: 50, paddingTop: 6, ...side }}>
        <span className={popoverClassName} style={{ display: 'flex', flexDirection: 'column', gap: 4, width: 'max-content', maxWidth: '16rem' }}>
          <span>{locked ? message : grantLabel}</span>
          {locked && (
            <a href={requestUrl!} target="_blank" rel="noopener noreferrer" className={linkClassName}>
              {linkText}
            </a>
          )}
        </span>
      </span>
    </span>
  )
}
