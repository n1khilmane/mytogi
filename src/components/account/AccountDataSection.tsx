/**
 * Settings card for data rights (SEC-5): export everything, disconnect Google, delete the
 * account. Each destructive action sits behind a confirm dialog. Deletion re-authenticates:
 * password accounts type their password; Google-only accounts type the phrase (the server
 * also requires a recent sign-in and says so in the error).
 */
import { useState } from 'react';
import { toast } from 'sonner';
import { Download, Loader2, Trash2, Unplug } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Separator } from '@/components/ui/separator';
import { useAuth } from '@/contexts/AuthContext';
import { authApi } from '@/lib/api';

const CONFIRM_PHRASE = 'DELETE MY ACCOUNT';

function errorMessage(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : fallback;
}

export function AccountDataSection() {
  const { user, deleteAccount, refreshUser } = useAuth();
  const [exporting, setExporting] = useState(false);
  const [disconnectOpen, setDisconnectOpen] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [password, setPassword] = useState('');
  const [phrase, setPhrase] = useState('');

  const hasPassword = user?.hasPassword ?? false;
  const canDelete = hasPassword ? password.length > 0 : phrase.trim() === CONFIRM_PHRASE;

  const handleExport = async () => {
    setExporting(true);
    try {
      const blob = await authApi.exportData();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'togi-export.json';
      a.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      toast.error(errorMessage(error, 'Export failed'));
    } finally {
      setExporting(false);
    }
  };

  const handleDisconnect = async () => {
    setDisconnecting(true);
    try {
      await authApi.disconnectGoogle();
      await refreshUser();
      setDisconnectOpen(false);
      toast.success('Google disconnected');
    } catch (error) {
      toast.error(errorMessage(error, 'Failed to disconnect Google'));
    } finally {
      setDisconnecting(false);
    }
  };

  const handleDelete = async () => {
    setDeleting(true);
    try {
      await deleteAccount(hasPassword ? { password } : { confirm: phrase.trim() });
      // clearLocal() dropped the user; ProtectedRoute sends the page to login.
    } catch (error) {
      toast.error(errorMessage(error, 'Failed to delete account'));
      setDeleting(false);
    }
  };

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Your data</CardTitle>
          <CardDescription>Download a copy, disconnect Google, or delete your account.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">
              Export your profile, commitments, tasks, contacts, contexts and drafts as JSON.
            </p>
            <Button variant="outline" onClick={handleExport} disabled={exporting} className="w-full sm:w-auto">
              {exporting ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Download className="w-4 h-4 mr-2" />}
              Export my data
            </Button>
          </div>

          {user?.hasGoogleConnected && (
            <>
              <Separator />
              <div className="space-y-2">
                <p className="text-sm text-muted-foreground">
                  Revoke Togi's access to your Google account and stop email and meeting scans. Your existing data stays.
                </p>
                <Button variant="outline" onClick={() => setDisconnectOpen(true)} className="w-full sm:w-auto">
                  <Unplug className="w-4 h-4 mr-2" />
                  Disconnect Google
                </Button>
              </div>
            </>
          )}

          <Separator />
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">
              Permanently delete your account and all of your data, and sign out everywhere. This cannot be undone.
            </p>
            <Button variant="destructive" onClick={() => setDeleteOpen(true)} className="w-full sm:w-auto">
              <Trash2 className="w-4 h-4 mr-2" />
              Delete account
            </Button>
          </div>
        </CardContent>
      </Card>

      <Dialog open={disconnectOpen} onOpenChange={setDisconnectOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Disconnect Google?</DialogTitle>
            <DialogDescription>
              Togi will stop reading your Gmail and Calendar and revoke its access at Google. You can reconnect later.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDisconnectOpen(false)} disabled={disconnecting}>
              Cancel
            </Button>
            <Button onClick={handleDisconnect} disabled={disconnecting}>
              {disconnecting && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
              Disconnect
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog
        open={deleteOpen}
        onOpenChange={(open) => {
          if (deleting) return;
          setDeleteOpen(open);
          if (!open) {
            setPassword('');
            setPhrase('');
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete your account?</DialogTitle>
            <DialogDescription>
              This permanently deletes your commitments, tasks, contacts, drafts and everything else Togi stores about you,
              revokes Google access, and signs out every device including the extension. It cannot be undone.
            </DialogDescription>
          </DialogHeader>
          {hasPassword ? (
            <div className="space-y-2">
              <Label htmlFor="delete-password">Enter your password to confirm</Label>
              <Input
                id="delete-password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
          ) : (
            <div className="space-y-2">
              <Label htmlFor="delete-phrase">
                Type <strong>{CONFIRM_PHRASE}</strong> to confirm
              </Label>
              <Input id="delete-phrase" value={phrase} onChange={(e) => setPhrase(e.target.value)} />
              <p className="text-xs text-muted-foreground">
                If you signed in a while ago you will be asked to sign in again first.
              </p>
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteOpen(false)} disabled={deleting}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={handleDelete} disabled={!canDelete || deleting}>
              {deleting && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
              Delete everything
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
