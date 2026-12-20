/**
 * Cadence Defaults section for the Settings page (Prioritization v8 §3).
 *
 * Renders the four context-type defaults as editable inline numbers with the
 * system seed as placeholder. Bulk-saves to /api/cadence-defaults/user.
 *
 * Per-account/per-context overrides are managed from each card on the dashboard,
 * not here — this surface is type-level only.
 */
import { useEffect, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { cadenceApi } from '@/lib/api';
import { queryKeys } from '@/lib/queryClient';

const TYPES: Array<{ key: string; label: string; hint: string }> = [
  { key: 'deal', label: 'Active sales deal', hint: 'Most SEs prefer 3 days, but adjust based on your customer base' },
  { key: 'project', label: 'Partner / non-customer', hint: 'Longer cycles — 5 days is a common starting point' },
  { key: 'program', label: 'Procurement / legal long-cycle', hint: '7 days reflects typical procurement turnaround' },
  { key: 'internal', label: 'Internal cross-functional', hint: 'Internal asks usually clear in 2 days' },
];

export function CadenceDefaultsSection() {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: queryKeys.cadenceDefaults,
    queryFn: cadenceApi.list,
  });

  // Local edit buffer keyed by context_type.
  const [draft, setDraft] = useState<Record<string, number>>({});
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (data) {
      const base: Record<string, number> = { ...data.system_defaults };
      Object.assign(base, data.user_type_defaults);
      setDraft(base);
      setDirty(false);
    }
  }, [data]);

  const save = useMutation({
    mutationFn: () => {
      const payload = TYPES.map((t) => ({
        context_type: t.key,
        cadence_days: draft[t.key] ?? data?.system_defaults[t.key] ?? 3,
      }));
      return cadenceApi.upsertUserDefaults(payload);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.cadenceDefaults });
      toast.success('Cadence defaults saved');
      setDirty(false);
    },
    onError: () => toast.error('Failed to save cadence defaults'),
  });

  if (isLoading || !data) {
    return <div className="text-sm text-muted-foreground">Loading cadence defaults…</div>;
  }

  return (
    <section className="space-y-4">
      <div>
        <h3 className="text-base font-semibold">Cadence defaults</h3>
        <p className="mt-1 text-sm text-muted-foreground">
          How many business days before a counterparty response is overdue. Used to compute
          envisioned timelines for waiting-ons when no explicit deadline exists.
        </p>
      </div>

      <div className="space-y-3 rounded-lg border bg-card p-4">
        {TYPES.map((t) => {
          const system = data.system_defaults[t.key];
          const value = draft[t.key] ?? system ?? 3;
          return (
            <div key={t.key} className="grid grid-cols-[1fr_auto] items-center gap-4">
              <div className="min-w-0">
                <Label htmlFor={`cadence-${t.key}`} className="text-sm font-medium">
                  {t.label}
                </Label>
                <p className="mt-0.5 text-xs text-muted-foreground">{t.hint}</p>
              </div>
              <div className="flex items-center gap-2">
                <Input
                  id={`cadence-${t.key}`}
                  type="number"
                  min={1}
                  max={60}
                  value={value}
                  onChange={(e) => {
                    const v = parseInt(e.target.value, 10);
                    if (Number.isNaN(v)) return;
                    setDraft((prev) => ({ ...prev, [t.key]: v }));
                    setDirty(true);
                  }}
                  className="w-20"
                />
                <span className="w-20 text-xs text-muted-foreground">
                  business {value === 1 ? 'day' : 'days'}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      <div className="flex items-center justify-end gap-2">
        <Button
          variant="ghost"
          size="sm"
          disabled={!dirty}
          onClick={() => {
            const base: Record<string, number> = { ...data.system_defaults };
            Object.assign(base, data.user_type_defaults);
            setDraft(base);
            setDirty(false);
          }}
        >
          Reset
        </Button>
        <Button size="sm" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? 'Saving…' : 'Save'}
        </Button>
      </div>
    </section>
  );
}
