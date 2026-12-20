import { createRoot } from 'react-dom/client';
import { useState, useEffect } from 'react';
import { CheckCircle2, XCircle, Loader2, ExternalLink, LogOut, AlertTriangle, X, IdCard } from 'lucide-react';
import { storage, DEFAULT_API_URL } from '../lib/storage';
import { validateToken, fetchIdentity, updateIdentity, type BackendUserIdentity } from '../lib/api';
import { refreshSession, signInWithGoogle, signOut } from '../lib/session';
import './popup.css';

type ConnectionState = 'checking' | 'connected' | 'disconnected' | 'identity-confirm';

function Popup() {
  const [connState, setConnState] = useState<ConnectionState>('checking');
  const [apiUrlInput, setApiUrlInput] = useState(DEFAULT_API_URL);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorKind, setErrorKind] = useState<'auth' | 'network' | null>(null);

  // v2.2 Identity confirm state
  const [identity, setIdentity] = useState<BackendUserIdentity | null>(null);
  const [identitySaving, setIdentitySaving] = useState(false);
  const [variationInput, setVariationInput] = useState('');
  const [aliasInput, setAliasInput] = useState('');
  const [domainInput, setDomainInput] = useState('');

  useEffect(() => {
    async function check() {
      const [token, apiUrl] = await Promise.all([storage.getToken(), storage.getApiUrl()]);
      setApiUrlInput(apiUrl);

      if (!token) {
        setConnState('disconnected');
        return;
      }

      let result = await validateToken(token, apiUrl);
      if (!result.ok && result.reason === 'auth') {
        // Access tokens live minutes: renew from the stored session before giving up.
        const fresh = await refreshSession(true); // through the service worker
        if (fresh) result = await validateToken(fresh, apiUrl);
      }
      if (!result.ok) {
        // Never clear tokens here: only session.ts does, on a 401 from the refresh endpoint.
        setConnState('disconnected');
        return;
      }

      // Token good — decide whether to show identity-confirm or jump to connected.
      const confirmed = await storage.getIdentityConfirmed();
      if (confirmed) {
        setConnState('connected');
        return;
      }
      try {
        const id = await fetchIdentity();
        setIdentity(id);
        setConnState('identity-confirm');
      } catch {
        // If the identity endpoint isn't available (older backend), skip onboarding.
        await storage.setIdentityConfirmed(true);
        setConnState('connected');
      }
    }
    check();
  }, []);

  async function handleConnect() {
    setSaving(true);
    setError(null);
    setErrorKind(null);
    try {
      if (__TOGI_DEV__) await storage.setApiUrl(apiUrlInput.trim() || DEFAULT_API_URL);
      await signInWithGoogle();
    } catch (err) {
      setSaving(false);
      setError(err instanceof Error ? err.message : 'Sign-in failed. Please try again.');
      setErrorKind('auth');
      return;
    }
    setSaving(false);

    // After connect, fetch identity and surface the confirm step on first run.
    try {
      const id = await fetchIdentity();
      setIdentity(id);
      setConnState('identity-confirm');
    } catch {
      await storage.setIdentityConfirmed(true);
      setConnState('connected');
    }
  }

  async function handleDisconnect() {
    await signOut(); // revokes this extension session server-side
    setIdentity(null);
    setConnState('disconnected');
  }

  function updateIdentityLocal(updater: (prev: BackendUserIdentity) => BackendUserIdentity) {
    setIdentity((prev) => (prev ? updater(prev) : prev));
  }

  function addTag(
    key: 'nameVariations' | 'emailAliases' | 'organizationDomains',
    value: string
  ) {
    const trimmed = value.trim().replace(/^@/, '');
    if (!trimmed || !identity) return;
    if (identity[key].includes(trimmed)) return;
    updateIdentityLocal((prev) => ({ ...prev, [key]: [...prev[key], trimmed] }));
  }

  function removeTag(
    key: 'nameVariations' | 'emailAliases' | 'organizationDomains',
    value: string
  ) {
    updateIdentityLocal((prev) => ({ ...prev, [key]: prev[key].filter((v) => v !== value) }));
  }

  async function handleSaveIdentity() {
    if (!identity) return;
    setIdentitySaving(true);
    try {
      await updateIdentity({
        displayName: identity.displayName,
        nameVariations: identity.nameVariations,
        emailAliases: identity.emailAliases,
        organizationDomains: identity.organizationDomains,
      });
      await storage.setIdentityConfirmed(true);
      setConnState('connected');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to save identity';
      setError(msg);
      setErrorKind(null);
    } finally {
      setIdentitySaving(false);
    }
  }

  async function handleSkipIdentity() {
    // Mark confirmed locally — the values already persist on the backend (seeded
    // from Google). User can revisit in dashboard Settings → Identity.
    await storage.setIdentityConfirmed(true);
    setConnState('connected');
  }

  if (connState === 'checking') {
    return (
      <div className="popup-shell flex items-center justify-center p-8">
        <Loader2 className="w-5 h-5 animate-spin text-muted" />
      </div>
    );
  }

  if (connState === 'identity-confirm' && identity) {
    return (
      <div className="popup-shell">
        <div className="px-4 py-3 border-b border-border flex items-center gap-2">
          <div className="w-6 h-6 rounded bg-primary flex items-center justify-center">
            <span className="text-[11px] font-bold text-white">T</span>
          </div>
          <span className="font-semibold text-sm">Togi</span>
        </div>

        <div className="p-4 space-y-3">
          <div className="flex items-center gap-2 bg-blue-50 border border-blue-200 rounded-lg px-3 py-2.5">
            <IdCard className="w-4 h-4 text-blue-600 flex-shrink-0" />
            <div>
              <p className="text-xs font-medium text-blue-800">Confirm your identity</p>
              <p className="text-[11px] text-blue-600">
                Togi uses this to decide whether a request in your inbox is meant for you.
              </p>
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="text-[11px] font-medium text-foreground">Display name</label>
            <input
              type="text"
              value={identity.displayName || ''}
              onChange={(e) => updateIdentityLocal((prev) => ({ ...prev, displayName: e.target.value || null }))}
              placeholder="Your full name"
              className="w-full px-2.5 py-2 text-[11px] border border-border rounded-lg bg-background text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-1"
            />
          </div>

          <TagEditor
            label="Name variations"
            hint="Short forms or nicknames others may use."
            tags={identity.nameVariations}
            input={variationInput}
            setInput={setVariationInput}
            onAdd={() => { addTag('nameVariations', variationInput); setVariationInput(''); }}
            onRemove={(v) => removeTag('nameVariations', v)}
            placeholder="e.g., Tom"
          />

          <TagEditor
            label="Email aliases"
            hint="Other addresses that deliver to you."
            tags={identity.emailAliases}
            input={aliasInput}
            setInput={setAliasInput}
            onAdd={() => { addTag('emailAliases', aliasInput); setAliasInput(''); }}
            onRemove={(v) => removeTag('emailAliases', v)}
            placeholder="alias@example.com"
          />

          <TagEditor
            label="Organization domains"
            hint="Domains owned by your company."
            tags={identity.organizationDomains}
            input={domainInput}
            setInput={setDomainInput}
            onAdd={() => { addTag('organizationDomains', domainInput); setDomainInput(''); }}
            onRemove={(v) => removeTag('organizationDomains', v)}
            placeholder="example.com"
          />

          {error && (
            <div className="flex gap-2 rounded-lg px-3 py-2 text-[11px] bg-red-50 border border-red-200 text-red-700">
              <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <div className="flex gap-2">
            <button
              onClick={handleSaveIdentity}
              disabled={identitySaving}
              className="flex-1 flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-primary text-primary-foreground text-xs font-medium hover:opacity-90 disabled:opacity-50 transition-opacity"
            >
              {identitySaving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              {identitySaving ? 'Saving…' : 'Save & continue'}
            </button>
            <button
              onClick={handleSkipIdentity}
              disabled={identitySaving}
              className="px-3 py-2 rounded-lg border border-border text-xs text-muted-foreground hover:bg-muted transition-colors"
            >
              Skip
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (connState === 'connected') {
    return (
      <div className="popup-shell">
        <div className="px-4 py-3 border-b border-border flex items-center gap-2">
          <div className="w-6 h-6 rounded bg-primary flex items-center justify-center">
            <span className="text-[11px] font-bold text-white">T</span>
          </div>
          <span className="font-semibold text-sm">Togi</span>
        </div>

        <div className="p-4 space-y-3">
          <div className="flex items-center gap-2 bg-green-50 border border-green-200 rounded-lg px-3 py-2.5">
            <CheckCircle2 className="w-4 h-4 text-green-600 flex-shrink-0" />
            <div>
              <p className="text-xs font-medium text-green-800">Connected</p>
              <p className="text-[11px] text-green-600">Togi sidebar is active in Gmail</p>
            </div>
          </div>

          <button
            onClick={() => storage.getDashboardUrl().then((url) => chrome.tabs.create({ url }))}
            className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg border border-border bg-card hover:bg-muted text-xs font-medium transition-colors"
          >
            <ExternalLink className="w-3.5 h-3.5" />
            Open Togi Dashboard
          </button>

          <button
            onClick={handleDisconnect}
            className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg border border-border text-xs text-muted-foreground hover:bg-muted hover:text-destructive transition-colors"
          >
            <LogOut className="w-3.5 h-3.5" />
            Disconnect
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="popup-shell">
      <div className="px-4 py-3 border-b border-border flex items-center gap-2">
        <div className="w-6 h-6 rounded bg-primary flex items-center justify-center">
          <span className="text-[11px] font-bold text-white">T</span>
        </div>
        <span className="font-semibold text-sm">Togi</span>
      </div>

      <div className="p-4 space-y-3">
        <div className="flex items-center gap-2 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2.5">
          <XCircle className="w-4 h-4 text-amber-600 flex-shrink-0" />
          <div>
            <p className="text-xs font-medium text-amber-800">Not connected</p>
            <p className="text-[11px] text-amber-600">Sign in with the Google account you use for Togi</p>
          </div>
        </div>

        <p className="text-[11px] text-muted-foreground leading-relaxed">
          Use the same Google account you connected on <strong>app.togi.example</strong>. New here? Sign up there first.
        </p>

        {/* Backend URL — dev builds only (TOGI_DEV=1). Store builds are pinned to DEFAULT_API_URL. */}
        {__TOGI_DEV__ && (
        <div className="space-y-1.5">
          <label className="text-[11px] font-medium text-foreground">Backend URL</label>
          <input
            type="text"
            value={apiUrlInput}
            onChange={(e) => setApiUrlInput(e.target.value)}
            placeholder="http://localhost:3001"
            className="w-full px-2.5 py-2 text-[11px] border border-border rounded-lg bg-background text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-1"
          />
          <p className="text-[10px] text-muted-foreground">
            Change this if your backend runs on a custom domain or port.
          </p>
        </div>
        )}

        {error && (
          <div className={`flex gap-2 rounded-lg px-3 py-2 text-[11px] ${
            errorKind === 'network'
              ? 'bg-orange-50 border border-orange-200 text-orange-800'
              : 'bg-red-50 border border-red-200 text-red-700'
          }`}>
            <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <button
          onClick={handleConnect}
          disabled={saving}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-primary text-primary-foreground text-xs font-medium hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed transition-opacity"
        >
          {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
          {saving ? 'Signing in...' : 'Sign in with Google'}
        </button>
      </div>
    </div>
  );
}

interface TagEditorProps {
  label: string;
  hint: string;
  tags: string[];
  input: string;
  setInput: (v: string) => void;
  onAdd: () => void;
  onRemove: (v: string) => void;
  placeholder: string;
}

function TagEditor({ label, hint, tags, input, setInput, onAdd, onRemove, placeholder }: TagEditorProps) {
  return (
    <div className="space-y-1.5">
      <label className="text-[11px] font-medium text-foreground">{label}</label>
      <p className="text-[10px] text-muted-foreground">{hint}</p>
      {tags.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {tags.map((tag) => (
            <span
              key={tag}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-muted text-[10px] text-foreground"
            >
              {tag}
              <button
                type="button"
                onClick={() => onRemove(tag)}
                aria-label={`Remove ${tag}`}
                className="hover:text-destructive"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          ))}
        </div>
      )}
      <div className="flex gap-1">
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              onAdd();
            }
          }}
          placeholder={placeholder}
          className="flex-1 px-2.5 py-1.5 text-[11px] border border-border rounded-lg bg-background text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-1"
        />
        <button
          type="button"
          onClick={onAdd}
          className="px-2.5 py-1.5 rounded-lg border border-border text-[11px] text-foreground hover:bg-muted transition-colors"
        >
          Add
        </button>
      </div>
    </div>
  );
}

const root = document.getElementById('popup-root');
if (root) {
  createRoot(root).render(<Popup />);
}
