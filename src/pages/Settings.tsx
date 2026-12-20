import { useState, useEffect } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/contexts/AuthContext';
import { useScanGmail, useScanMeetings } from '@/hooks/useApi';
import { apiClient, authApi } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Separator } from '@/components/ui/separator';
import { Badge } from '@/components/ui/badge';
import { ThemeToggle } from '@/components/ui/theme-toggle';
import { CadenceDefaultsSection } from '@/components/counterparty/CadenceDefaultsSection';
import { AccountDataSection } from '@/components/account/AccountDataSection';
import { FollowupSettingsSection } from '@/components/counterparty/FollowupSettingsSection';
import {
  Mail,
  Calendar,
  Database,
  User,
  LogOut,
  RefreshCw,
  CheckCircle2,
  XCircle,
  Loader2,
  Puzzle,
  Palette,
  IdCard,
  X,
  Save,
  Users,
  Upload,
  Trash2
} from 'lucide-react';
import { toast } from 'sonner';

type UserIdentity = {
  displayName: string | null;
  nameVariations: string[];
  emailAliases: string[];
  organizationDomains: string[];
  primaryEmail: string;
  sentBackfillStatus: string | null;
};

type OrgMember = {
  name: string;
  email: string;
  title?: string | null;
  managerEmail?: string | null;
  dept?: string | null;
};

type OrgChart = {
  sourceFormat: string;
  sourceFilename: string | null;
  memberCount: number;
  parsedAt: string;
  updatedAt: string;
  members: OrgMember[];
};

/** Per-user default due date for waiting-ons (drives the manual add dialog pre-fill AND
 *  the soft estimated dates on the Awaiting list). Off = no default ("N/A"). */
function WaitingOnDefaultDueSection() {
  // /me is single-sourced from AuthContext (rollout 05 P4) — this section used
  // to re-fetch it on every mount for a field the context already holds.
  const { user, isLoading } = useAuth();
  const [enabled, setEnabled] = useState(true);
  const [days, setDays] = useState(7);
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (isLoading) return;
    // Resolve `loaded` even when /me failed and there is no cached user —
    // the defaults render instead of a stuck "Loading…".
    if (user) {
      const v = user.waitingOnDefaultDueDays;
      if (v == null) { setEnabled(true); setDays(7); }   // unset → default 7
      else if (v === 0) { setEnabled(false); }            // off
      else { setEnabled(true); setDays(v); }
    }
    setLoaded(true);
  }, [user, isLoading]);

  const save = async () => {
    setSaving(true);
    try {
      const val = enabled ? Math.max(1, Math.round(days || 7)) : 0;
      await authApi.updateMe({ waitingOnDefaultDueDays: val });
      toast.success('Default due date saved');
    } catch {
      toast.error('Could not save the default due date');
    } finally {
      setSaving(false);
    }
  };

  if (!loaded) return <div className="text-sm text-muted-foreground">Loading…</div>;

  return (
    <div className="space-y-3">
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => setEnabled(e.target.checked)}
          className="h-4 w-4"
        />
        Give new waiting-ons a default due date
      </label>
      {enabled ? (
        <div className="flex items-center gap-2 text-sm">
          <span className="text-muted-foreground">Default:</span>
          <Input
            type="number"
            min={1}
            value={days}
            onChange={(e) => setDays(parseInt(e.target.value, 10) || 0)}
            className="w-20"
          />
          <span className="text-muted-foreground">days from when it's created</span>
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">
          New waiting-ons will have no due date (N/A) until you set one on each.
        </p>
      )}
      <Button size="sm" onClick={save} disabled={saving}>
        {saving ? 'Saving…' : 'Save'}
      </Button>
    </div>
  );
}

/** Analytics load chart: hours per working day the user can commit (empty = default 6). */
function DailyCapacitySection() {
  const { user, isLoading } = useAuth();
  const queryClient = useQueryClient();
  const [hours, setHours] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!isLoading && user) setHours(user.dailyCapacityHours == null ? '' : String(user.dailyCapacityHours));
  }, [user, isLoading]);

  const save = async () => {
    setSaving(true);
    try {
      const n = parseInt(hours, 10);
      const val = Number.isFinite(n) ? Math.max(1, Math.min(16, n)) : null;
      await authApi.updateMe({ dailyCapacityHours: val });
      queryClient.invalidateQueries({ queryKey: ['analytics'] }); // load chart uses capacity
      setHours(val == null ? '' : String(val));
      toast.success('Capacity saved');
    } catch {
      toast.error('Could not save your capacity');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-sm">
        <Input
          type="number"
          min={1}
          max={16}
          placeholder="6"
          aria-label="Hours per working day"
          value={hours}
          onChange={(e) => setHours(e.target.value)}
          className="w-20"
        />
        <span className="text-muted-foreground">hours per working day (empty = 6)</span>
      </div>
      <Button size="sm" onClick={save} disabled={saving}>
        {saving ? 'Saving…' : 'Save'}
      </Button>
    </div>
  );
}

export default function Settings() {
  const { user, logout, logoutEverywhere, connectGoogle } = useAuth();
  const scanGmail = useScanGmail();
  const scanMeetings = useScanMeetings();
  const [hubspotKey, setHubspotKey] = useState('');
  const [hubspotConnected, setHubspotConnected] = useState(false);
  const [hubspotPortalId, setHubspotPortalId] = useState('');
  const [hubspotSaving, setHubspotSaving] = useState(false);

  // v2.2 detection fixes — User Identity (Gate 2 anchor)
  const [identity, setIdentity] = useState<UserIdentity | null>(null);
  const [identityDirty, setIdentityDirty] = useState(false);
  const [identitySaving, setIdentitySaving] = useState(false);
  const [variationInput, setVariationInput] = useState('');
  const [aliasInput, setAliasInput] = useState('');
  const [domainInput, setDomainInput] = useState('');

  // Role description — feeds commitment detector (overrides User.role enum)
  const [roleDescription, setRoleDescription] = useState('');
  const [roleLoaded, setRoleLoaded] = useState('');
  const [roleSaving, setRoleSaving] = useState(false);

  // Org chart — uploaded directory used by detection's Gate 2 to suppress
  // commitments addressed to other people in the user's organisation.
  const [orgChart, setOrgChart] = useState<OrgChart | null>(null);
  const [orgChartLoading, setOrgChartLoading] = useState(true);
  const [orgChartUploading, setOrgChartUploading] = useState(false);
  const [orgChartShowAll, setOrgChartShowAll] = useState(false);

  const hasGoogleConnected = user?.hasGoogleConnected;

  // Check HubSpot connection status on mount
  useEffect(() => {
    apiClient.get('/api/integrations/hubspot/status')
      .then(res => {
        setHubspotConnected(res.data.connected);
        setHubspotPortalId(res.data.portalId || '');
      })
      .catch(() => {});
  }, []);

  // Load user identity on mount
  useEffect(() => {
    apiClient.get('/api/profile/identity')
      .then(res => setIdentity(res.data as UserIdentity))
      .catch(() => {});
  }, []);

  // Load responsibility profile (404 = not yet created, treat as empty)
  useEffect(() => {
    apiClient.get('/api/profile/responsibility')
      .then(res => {
        const desc = (res.data?.roleDescription as string) || '';
        setRoleDescription(desc);
        setRoleLoaded(desc);
      })
      .catch(() => { setRoleLoaded(''); });
  }, []);

  // Load org chart on mount (404 = none uploaded yet)
  useEffect(() => {
    apiClient.get('/api/orgchart')
      .then(res => setOrgChart(res.data as OrgChart))
      .catch(() => setOrgChart(null))
      .finally(() => setOrgChartLoading(false));
  }, []);

  const handleOrgChartUpload = async (file: File) => {
    setOrgChartUploading(true);
    try {
      const ext = (file.name.split('.').pop() || '').toLowerCase();
      const fmt = ext === 'json' ? 'json' : ext === 'html' || ext === 'htm' ? 'html' : ext === 'csv' ? 'csv' : '';
      const form = new FormData();
      form.append('file', file);
      if (fmt) form.append('format', fmt);
      const res = await apiClient.post('/api/orgchart/upload', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      setOrgChart(res.data as OrgChart);
      toast.success(`Loaded ${(res.data as OrgChart).memberCount} org members`);
    } catch (error: any) {
      const msg = error.response?.data?.detail || 'Failed to upload org chart';
      toast.error(msg);
    } finally {
      setOrgChartUploading(false);
    }
  };

  const handleOrgChartDelete = async () => {
    if (!orgChart) return;
    if (!confirm('Remove org chart? Detection will fall back to identity-only Gate 2.')) return;
    try {
      await apiClient.delete('/api/orgchart');
      setOrgChart(null);
      toast.success('Org chart removed');
    } catch (error: any) {
      const msg = error.response?.data?.detail || 'Failed to remove org chart';
      toast.error(msg);
    }
  };

  const handleSaveRole = async () => {
    setRoleSaving(true);
    try {
      const res = await apiClient.put('/api/profile/responsibility', {
        roleDescription: roleDescription.trim() || null,
      });
      const desc = (res.data?.roleDescription as string) || '';
      setRoleDescription(desc);
      setRoleLoaded(desc);
      toast.success('Role saved');
    } catch (error: any) {
      const msg = error.response?.data?.detail || 'Failed to save role';
      toast.error(msg);
    } finally {
      setRoleSaving(false);
    }
  };

  const updateIdentityField = <K extends keyof UserIdentity>(key: K, value: UserIdentity[K]) => {
    setIdentity(prev => prev ? { ...prev, [key]: value } : prev);
    setIdentityDirty(true);
  };

  const addTag = (key: 'nameVariations' | 'emailAliases' | 'organizationDomains', value: string) => {
    const trimmed = value.trim();
    if (!trimmed || !identity) return;
    const existing = identity[key];
    if (existing.includes(trimmed)) return;
    updateIdentityField(key, [...existing, trimmed]);
  };

  const removeTag = (key: 'nameVariations' | 'emailAliases' | 'organizationDomains', value: string) => {
    if (!identity) return;
    updateIdentityField(key, identity[key].filter(v => v !== value));
  };

  const handleSaveIdentity = async () => {
    if (!identity) return;
    setIdentitySaving(true);
    // Flush any typed-but-not-yet-"Added" input so Save never silently drops it
    // (the reported bug: "Mire" / an alias left in the box was lost on Save).
    const mergePending = (arr: string[], pending: string) => {
      const t = pending.trim();
      return t && !arr.includes(t) ? [...arr, t] : arr;
    };
    const nameVariations = mergePending(identity.nameVariations, variationInput);
    const emailAliases = mergePending(identity.emailAliases, aliasInput);
    const organizationDomains = mergePending(identity.organizationDomains, domainInput);
    try {
      const res = await apiClient.put('/api/profile/identity', {
        displayName: identity.displayName,
        nameVariations,
        emailAliases,
        organizationDomains,
      });
      setIdentity(res.data as UserIdentity);
      setVariationInput('');
      setAliasInput('');
      setDomainInput('');
      setIdentityDirty(false);
      toast.success('Identity saved');
    } catch (error: any) {
      const msg = error.response?.data?.detail || 'Failed to save identity';
      toast.error(msg);
    } finally {
      setIdentitySaving(false);
    }
  };

  const handleConnectGoogle = async () => {
    try {
      await connectGoogle();
    } catch {
      // Error already handled
    }
  };

  const handleScanGmail = () => {
    scanGmail.mutate();
  };

  const handleScanMeetings = () => {
    scanMeetings.mutate();
  };

  const handleSaveHubSpot = async () => {
    if (!hubspotKey.trim()) {
      toast.error('Please enter an API key');
      return;
    }
    setHubspotSaving(true);
    try {
      const res = await apiClient.post('/api/integrations/hubspot', { apiKey: hubspotKey });
      setHubspotConnected(true);
      setHubspotPortalId(res.data.portalId || '');
      setHubspotKey('');
      toast.success('HubSpot connected successfully');
    } catch (error: any) {
      const msg = error.response?.data?.detail || 'Failed to connect HubSpot';
      toast.error(msg);
    } finally {
      setHubspotSaving(false);
    }
  };

  const handleDisconnectHubSpot = async () => {
    try {
      await apiClient.delete('/api/integrations/hubspot');
      setHubspotConnected(false);
      setHubspotPortalId('');
      toast.success('HubSpot disconnected');
    } catch {
      toast.error('Failed to disconnect HubSpot');
    }
  };

  return (
    <div className="min-h-screen bg-background">
      <div className="max-w-4xl mx-auto p-6 space-y-6">
        <div>
          <h1 className="text-3xl font-bold">Settings</h1>
          <p className="text-muted-foreground mt-1">
            Manage your account and integrations
          </p>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <User className="w-5 h-5" />
              Account
            </CardTitle>
            <CardDescription>Your account information</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label>Name</Label>
              <Input value={user?.name || 'Not set'} disabled />
            </div>
            <div className="space-y-2">
              <Label>Email</Label>
              <Input value={user?.email || ''} disabled />
            </div>
            <div className="space-y-2">
              <Label htmlFor="role-description">Role</Label>
              <Input
                id="role-description"
                value={roleDescription}
                placeholder="e.g. Technical Sales Engineer"
                onChange={(e) => setRoleDescription(e.target.value)}
              />
              <p className="text-xs text-muted-foreground">
                Free-text title used by the commitment detector to judge whether a request is in scope for you.
                Leave blank to fall back to the account default ({user?.role || 'standard'}).
              </p>
              <Button
                onClick={handleSaveRole}
                disabled={roleSaving || roleDescription.trim() === roleLoaded.trim()}
                variant="outline"
                size="sm"
              >
                {roleSaving ? (
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                ) : (
                  <Save className="w-4 h-4 mr-2" />
                )}
                Save role
              </Button>
            </div>
            <Separator />
            <div className="flex flex-col gap-2 sm:flex-row">
              <Button variant="destructive" onClick={logout} className="w-full sm:w-auto">
                <LogOut className="w-4 h-4 mr-2" />
                Log Out
              </Button>
              <Button
                variant="outline"
                onClick={() => logoutEverywhere().catch(() => {})}
                className="w-full sm:w-auto"
                title="Ends every session: other browsers and the Gmail extension"
              >
                <LogOut className="w-4 h-4 mr-2" />
                Sign out everywhere
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <IdCard className="w-5 h-5" />
              Identity
            </CardTitle>
            <CardDescription>
              How Togi recognizes you in emails and meetings. Used to decide whether a request is directed at you.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {!identity ? (
              <p className="text-sm text-muted-foreground">Loading…</p>
            ) : (
              <>
                <div className="space-y-2">
                  <Label htmlFor="identity-display-name">Display name</Label>
                  <Input
                    id="identity-display-name"
                    value={identity.displayName || ''}
                    placeholder="Full name as it appears in email"
                    onChange={(e) => updateIdentityField('displayName', e.target.value || null)}
                  />
                </div>

                <div className="space-y-2">
                  <Label>Name variations</Label>
                  <p className="text-xs text-muted-foreground">
                    Short forms or nicknames others use (e.g., "Tom", "T.").
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {identity.nameVariations.map((v) => (
                      <Badge key={v} variant="secondary" className="gap-1">
                        {v}
                        <button
                          type="button"
                          aria-label={`Remove ${v}`}
                          onClick={() => removeTag('nameVariations', v)}
                          className="hover:text-destructive"
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </Badge>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <Input
                      placeholder="Add a name variation"
                      value={variationInput}
                      onChange={(e) => setVariationInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          addTag('nameVariations', variationInput);
                          setVariationInput('');
                        }
                      }}
                    />
                    <Button
                      variant="outline"
                      onClick={() => { addTag('nameVariations', variationInput); setVariationInput(''); }}
                    >
                      Add
                    </Button>
                  </div>
                </div>

                <div className="space-y-2">
                  <Label>Email aliases</Label>
                  <p className="text-xs text-muted-foreground">
                    Other addresses that deliver to you (e.g., legacy or alias addresses).
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {identity.emailAliases.map((v) => (
                      <Badge key={v} variant="secondary" className="gap-1">
                        {v}
                        <button
                          type="button"
                          aria-label={`Remove ${v}`}
                          onClick={() => removeTag('emailAliases', v)}
                          className="hover:text-destructive"
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </Badge>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <Input
                      placeholder="alias@example.com"
                      value={aliasInput}
                      onChange={(e) => setAliasInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          addTag('emailAliases', aliasInput);
                          setAliasInput('');
                        }
                      }}
                    />
                    <Button
                      variant="outline"
                      onClick={() => { addTag('emailAliases', aliasInput); setAliasInput(''); }}
                    >
                      Add
                    </Button>
                  </div>
                </div>

                <div className="space-y-2">
                  <Label>Organization domains</Label>
                  <p className="text-xs text-muted-foreground">
                    Domains owned by your company. Internal mail from these is treated differently.
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {identity.organizationDomains.map((v) => (
                      <Badge key={v} variant="secondary" className="gap-1">
                        {v}
                        <button
                          type="button"
                          aria-label={`Remove ${v}`}
                          onClick={() => removeTag('organizationDomains', v)}
                          className="hover:text-destructive"
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </Badge>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <Input
                      placeholder="example.com"
                      value={domainInput}
                      onChange={(e) => setDomainInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          addTag('organizationDomains', domainInput.replace(/^@/, ''));
                          setDomainInput('');
                        }
                      }}
                    />
                    <Button
                      variant="outline"
                      onClick={() => {
                        addTag('organizationDomains', domainInput.replace(/^@/, ''));
                        setDomainInput('');
                      }}
                    >
                      Add
                    </Button>
                  </div>
                </div>

                {identity.sentBackfillStatus && identity.sentBackfillStatus !== 'complete' && (
                  <p className="text-xs text-muted-foreground">
                    Sent-folder backfill: <strong>{identity.sentBackfillStatus}</strong>. This populates
                    your reply-history index so we don't flag known correspondents as cold.
                  </p>
                )}

                <Separator />
                <Button
                  onClick={handleSaveIdentity}
                  disabled={
                    (!identityDirty
                      && !variationInput.trim()
                      && !aliasInput.trim()
                      && !domainInput.trim())
                    || identitySaving
                  }
                  className="w-full sm:w-auto"
                >
                  {identitySaving ? (
                    <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  ) : (
                    <Save className="w-4 h-4 mr-2" />
                  )}
                  Save identity
                </Button>
              </>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Users className="w-5 h-5" />
              Org Chart
            </CardTitle>
            <CardDescription>
              Upload your organisation's directory so Togi can tell when an email is addressed to a colleague, not you. Accepts JSON, HTML (with a <code>const orgData = {'{...}'}</code> literal), or CSV (<code>name,email,title,manager_email,dept</code>).
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {orgChartLoading ? (
              <p className="text-sm text-muted-foreground">Loading…</p>
            ) : (
              <>
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
                  <Input
                    id="orgchart-file"
                    type="file"
                    accept=".json,.html,.htm,.csv"
                    disabled={orgChartUploading}
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) handleOrgChartUpload(f);
                      e.target.value = '';
                    }}
                    className="flex-1"
                  />
                  {orgChartUploading && (
                    <span className="flex items-center gap-2 text-sm text-muted-foreground">
                      <Loader2 className="w-4 h-4 animate-spin" />
                      Parsing…
                    </span>
                  )}
                </div>

                {orgChart ? (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <Badge variant="secondary">{orgChart.memberCount} members</Badge>
                      <Badge variant="outline" className="uppercase">{orgChart.sourceFormat}</Badge>
                      {orgChart.sourceFilename && (
                        <span className="text-muted-foreground">{orgChart.sourceFilename}</span>
                      )}
                      <span className="text-muted-foreground">
                        · uploaded {new Date(orgChart.updatedAt).toLocaleDateString()}
                      </span>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={handleOrgChartDelete}
                        className="ml-auto"
                      >
                        <Trash2 className="w-4 h-4 mr-1" />
                        Remove
                      </Button>
                    </div>

                    <div className="rounded-md border max-h-64 overflow-y-auto">
                      <table className="w-full text-xs">
                        <thead className="sticky top-0 bg-background border-b">
                          <tr className="text-left text-muted-foreground">
                            <th className="px-3 py-2 font-medium">Name</th>
                            <th className="px-3 py-2 font-medium">Email</th>
                            <th className="px-3 py-2 font-medium">Title</th>
                            <th className="px-3 py-2 font-medium">Dept</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(orgChartShowAll ? orgChart.members : orgChart.members.slice(0, 12)).map((m) => (
                            <tr key={m.email} className="border-b last:border-b-0">
                              <td className="px-3 py-1.5">{m.name}</td>
                              <td className="px-3 py-1.5 text-muted-foreground">{m.email}</td>
                              <td className="px-3 py-1.5 text-muted-foreground">{m.title || '—'}</td>
                              <td className="px-3 py-1.5 text-muted-foreground">{m.dept || '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {orgChart.members.length > 12 && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setOrgChartShowAll(v => !v)}
                      >
                        {orgChartShowAll ? 'Show first 12' : `Show all ${orgChart.members.length}`}
                      </Button>
                    )}
                  </div>
                ) : (
                  <p className="flex items-center gap-2 text-sm text-muted-foreground">
                    <Upload className="w-4 h-4" />
                    No org chart uploaded. Detection falls back to identity-only Gate 2.
                  </p>
                )}
              </>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Mail className="w-5 h-5" />
              Gmail Integration
            </CardTitle>
            <CardDescription>
              Automatically extract action items from your emails
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="text-sm font-medium">Status:</span>
                {hasGoogleConnected ? (
                  <Badge variant="default" className="bg-green-500">
                    <CheckCircle2 className="w-3 h-3 mr-1" />
                    Connected
                  </Badge>
                ) : (
                  <Badge variant="secondary">
                    <XCircle className="w-3 h-3 mr-1" />
                    Not Connected
                  </Badge>
                )}
              </div>
              {!hasGoogleConnected && (
                <Button onClick={handleConnectGoogle} variant="outline">
                  Connect Google Account
                </Button>
              )}
            </div>

            {hasGoogleConnected && (
              <>
                <Separator />
                <div className="space-y-2">
                  <p className="text-sm text-muted-foreground">
                    Emails are scanned automatically every 5 minutes. You can also trigger a manual scan.
                  </p>
                  <Button
                    onClick={handleScanGmail}
                    disabled={scanGmail.isPending}
                    variant="outline"
                    className="w-full sm:w-auto"
                  >
                    {scanGmail.isPending ? (
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                    ) : (
                      <RefreshCw className="w-4 h-4 mr-2" />
                    )}
                    Scan Emails Now
                  </Button>
                </div>
              </>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Calendar className="w-5 h-5" />
              Google Calendar Integration
            </CardTitle>
            <CardDescription>
              Extract action items from meeting notes and descriptions
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="text-sm font-medium">Status:</span>
                {hasGoogleConnected ? (
                  <Badge variant="default" className="bg-green-500">
                    <CheckCircle2 className="w-3 h-3 mr-1" />
                    Connected
                  </Badge>
                ) : (
                  <Badge variant="secondary">
                    <XCircle className="w-3 h-3 mr-1" />
                    Not Connected
                  </Badge>
                )}
              </div>
              {!hasGoogleConnected && (
                <Button onClick={handleConnectGoogle} variant="outline">
                  Connect Google Account
                </Button>
              )}
            </div>

            {hasGoogleConnected && (
              <>
                <Separator />
                <div className="space-y-2">
                  <p className="text-sm text-muted-foreground">
                    Meetings are scanned automatically every 15 minutes. You can also trigger a manual scan.
                  </p>
                  <Button
                    onClick={handleScanMeetings}
                    disabled={scanMeetings.isPending}
                    variant="outline"
                    className="w-full sm:w-auto"
                  >
                    {scanMeetings.isPending ? (
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                    ) : (
                      <RefreshCw className="w-4 h-4 mr-2" />
                    )}
                    Scan Meetings Now
                  </Button>
                </div>
              </>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Database className="w-5 h-5" />
              HubSpot CRM Integration
            </CardTitle>
            <CardDescription>
              Connect deal context and prioritize tasks based on deal value
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center gap-2">
              <span className="text-sm font-medium">Status:</span>
              {hubspotConnected ? (
                <Badge variant="default" className="bg-green-600">
                  <CheckCircle2 className="w-3 h-3 mr-1" />
                  Connected{hubspotPortalId ? ` (Portal ${hubspotPortalId})` : ''}
                </Badge>
              ) : (
                <Badge variant="secondary">
                  <XCircle className="w-3 h-3 mr-1" />
                  Not Connected
                </Badge>
              )}
            </div>
            <Separator />
            {hubspotConnected ? (
              <div className="space-y-2">
                <p className="text-sm text-muted-foreground">
                  Your HubSpot CRM is connected. The AI agent can now update deals, log notes, and create contacts.
                </p>
                <Button variant="outline" onClick={handleDisconnectHubSpot} className="w-full sm:w-auto">
                  Disconnect HubSpot
                </Button>
              </div>
            ) : (
              <div className="space-y-2">
                <Label htmlFor="hubspot-key">HubSpot Private App Token</Label>
                <Input
                  id="hubspot-key"
                  type="password"
                  placeholder="Enter your HubSpot Private App token"
                  value={hubspotKey}
                  onChange={(e) => setHubspotKey(e.target.value)}
                />
                <p className="text-sm text-muted-foreground">
                  Create a Private App in HubSpot with CRM scopes and paste the token here.
                </p>
                <Button onClick={handleSaveHubSpot} disabled={hubspotSaving} className="w-full sm:w-auto">
                  {hubspotSaving && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
                  Connect HubSpot
                </Button>
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Puzzle className="w-5 h-5" />
              Gmail Add-on Connection
            </CardTitle>
            <CardDescription>
              Connect the Togi Gmail sidebar add-on to your account
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <ol className="text-sm text-muted-foreground space-y-1 list-decimal list-inside">
              <li>Install the Togi extension from the Chrome Web Store</li>
              <li>Click the Togi icon and choose <strong>Sign in with Google</strong></li>
              <li>Pick the Google account you connected above</li>
            </ol>
            <p className="text-xs text-muted-foreground">
              The extension stays signed in on its own. To sign it out, use <strong>Sign out everywhere</strong> above.
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Palette className="w-5 h-5" />
              Appearance
            </CardTitle>
            <CardDescription>Customize your visual experience</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <Label>Theme</Label>
                <p className="text-sm text-muted-foreground mt-1">Toggle between light and dark mode</p>
              </div>
              <ThemeToggle />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Preferences</CardTitle>
            <CardDescription>Customize your experience</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label>Scan Intervals</Label>
              <p className="text-sm text-muted-foreground">
                Email scans: Every 5 minutes<br />
                Meeting scans: Every 15 minutes<br />
                Follow-up checks: Every hour
              </p>
              <p className="text-xs text-muted-foreground mt-2">
                These intervals are configured on the server and cannot be changed from the UI
              </p>
            </div>
          </CardContent>
        </Card>

        {/* Counterparty Commitment Prioritization v8 §3 — cadence defaults */}
        <Card>
          <CardHeader>
            <CardTitle>Counterparty response timelines</CardTitle>
            <CardDescription>
              Tune how Togi infers response timelines for counterparties.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <CadenceDefaultsSection />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Waiting-on default due date</CardTitle>
            <CardDescription>
              When you track a waiting-on without a date, Togi can pre-fill one this far out
              (and show it as a soft estimate on the Awaiting list). Turn it off to leave new
              waiting-ons with no date.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <WaitingOnDefaultDueSection />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Daily capacity</CardTitle>
            <CardDescription>
              How many hours a working day you can commit, meetings included. Analytics compares
              next week&apos;s meetings and estimated task time against it.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <DailyCapacitySection />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Follow-up behavior</CardTitle>
            <CardDescription>
              Default for auto-drafting follow-up emails when a counterparty goes overdue.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <FollowupSettingsSection />
          </CardContent>
        </Card>
        <AccountDataSection />

      </div>
    </div>
  );
}
