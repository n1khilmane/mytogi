import { useCallback, useMemo, useRef, useState } from 'react';
import Papa from 'papaparse';
import { Upload, FileText, AlertCircle, CheckCircle2, X, Loader2 } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { cn } from '@/lib/utils';
import { detectPreset, type CsvPreset, type TogiField } from '@/lib/csv/presets';
import { inferMappingFromHeaders } from '@/lib/csv/heuristics';
import { normalizeRow, type NormalizedRow } from '@/lib/csv/normalize';
import { useImportTasks } from '@/hooks/useApi';
import type { BulkImportRow } from '@/lib/api';

type Step = 'upload' | 'preview' | 'importing' | 'done';

const TOGI_FIELDS: { key: TogiField; label: string; required: boolean }[] = [
  { key: 'title', label: 'Title', required: true },
  { key: 'description', label: 'Description', required: false },
  { key: 'dueDate', label: 'Due date', required: false },
  { key: 'priority', label: 'Priority', required: false },
  { key: 'status', label: 'Status', required: false },
  { key: 'notes', label: 'Notes', required: false },
];

const UNMAPPED = '__unmapped__';

const UI_STATUS_TO_BACKEND: Record<NormalizedRow['status'], BulkImportRow['status']> = {
  'not-categorized': 'not_categorized',
  'needs-attention': 'needs_attention',
  pending: 'pending',
  scheduled: 'scheduled',
  completed: 'completed',
};

interface ImportCsvModalProps {
  open: boolean;
  onClose: () => void;
}

export function ImportCsvModal({ open, onClose }: ImportCsvModalProps) {
  const [step, setStep] = useState<Step>('upload');
  const [fileName, setFileName] = useState<string>('');
  const [headers, setHeaders] = useState<string[]>([]);
  const [rawRows, setRawRows] = useState<Record<string, string>[]>([]);
  const [preset, setPreset] = useState<CsvPreset | null>(null);
  const [mapping, setMapping] = useState<Partial<Record<TogiField, string>>>({});
  const [parseError, setParseError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [resultSummary, setResultSummary] = useState<{ imported: number; skipped: number; errors: { row: number; error: string }[] } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const importMutation = useImportTasks();

  const resetAll = () => {
    setStep('upload');
    setFileName('');
    setHeaders([]);
    setRawRows([]);
    setPreset(null);
    setMapping({});
    setParseError(null);
    setResultSummary(null);
  };

  const handleClose = () => {
    resetAll();
    onClose();
  };

  const handleFile = useCallback((file: File) => {
    if (!file) return;
    setFileName(file.name);
    setParseError(null);
    Papa.parse<Record<string, string>>(file, {
      header: true,
      skipEmptyLines: true,
      dynamicTyping: false,
      complete: (results) => {
        const fields = (results.meta.fields ?? []).filter(Boolean);
        if (fields.length === 0 || results.data.length === 0) {
          setParseError('The file appears to be empty or missing a header row.');
          return;
        }
        const detected = detectPreset(fields);
        const heuristicMapping = inferMappingFromHeaders(fields);
        const mergedMapping: Partial<Record<TogiField, string>> = { ...heuristicMapping };
        if (detected) {
          for (const [field, col] of Object.entries(detected.mapping) as [TogiField, string][]) {
            if (fields.includes(col)) mergedMapping[field] = col;
          }
        }
        setHeaders(fields);
        setRawRows(results.data);
        setPreset(detected);
        setMapping(mergedMapping);
        setStep('preview');
      },
      error: (err) => {
        setParseError(err.message || 'Failed to parse CSV.');
      },
    });
  }, []);

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) handleFile(file);
  };

  const normalizedRows = useMemo(() => {
    return rawRows.map((r) => normalizeRow(r, mapping));
  }, [rawRows, mapping]);

  const rowsWithTitle = useMemo(
    () => normalizedRows.filter((r) => !!r.title),
    [normalizedRows]
  );
  const unparseableDates = useMemo(() => {
    const dueCol = mapping.dueDate;
    if (!dueCol) return 0;
    return rawRows.reduce((acc, row, i) => {
      const raw = row[dueCol];
      if (raw && raw.trim() && !normalizedRows[i].dueDate) return acc + 1;
      return acc;
    }, 0);
  }, [rawRows, normalizedRows, mapping.dueDate]);

  const canImport = !!mapping.title && rowsWithTitle.length > 0 && !importMutation.isPending;

  const doImport = async () => {
    if (!canImport) return;
    setStep('importing');

    const payloadRows: BulkImportRow[] = normalizedRows
      .filter((r) => !!r.title)
      .map((r) => ({
        title: r.title as string,
        description: r.description,
        priority: r.priority,
        status: UI_STATUS_TO_BACKEND[r.status],
        dueDate: r.dueDate,
        notes: r.notes,
      }));

    const platform = preset?.id;

    // Chunk at 500 rows
    const CHUNK = 500;
    let imported = 0;
    let skipped = normalizedRows.filter((r) => !r.title).length;
    const errors: { row: number; error: string }[] = normalizedRows
      .map((r, idx) => (r.title ? null : { row: idx, error: 'missing title' }))
      .filter((e): e is { row: number; error: string } => !!e);

    try {
      for (let i = 0; i < payloadRows.length; i += CHUNK) {
        const chunk = payloadRows.slice(i, i + CHUNK);
        const result = await importMutation.mutateAsync({ rows: chunk, sourcePlatform: platform });
        imported += result.imported;
        skipped += result.skipped;
        errors.push(...result.errors.map((e) => ({ ...e, row: e.row + i })));
      }
      setResultSummary({ imported, skipped, errors });
      setStep('done');
    } catch {
      setStep('preview');
    }
  };

  const renderUpload = () => (
    <>
      <DialogHeader>
        <DialogTitle>Import tasks from CSV</DialogTitle>
        <DialogDescription>
          Bring your tasks in from Asana, Trello, Todoist, Notion, Linear, Monday, TickTick — or any custom CSV.
        </DialogDescription>
      </DialogHeader>
      <div
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        onClick={() => fileInputRef.current?.click()}
        className={cn(
          'mt-4 border-2 border-dashed rounded-xl p-10 flex flex-col items-center justify-center gap-2 cursor-pointer transition-colors',
          dragging ? 'border-togi-violet bg-togi-violet/5' : 'border-border hover:border-togi-violet/60 hover:bg-accent/5'
        )}
      >
        <Upload className="w-8 h-8 text-muted-foreground" />
        <p className="text-sm font-medium">Drop a CSV here, or click to browse</p>
        <p className="text-xs text-muted-foreground">Max 2000 rows per import</p>
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,text/csv"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) handleFile(file);
            e.target.value = '';
          }}
        />
      </div>
      {parseError && (
        <div className="mt-3 flex items-start gap-2 text-sm text-destructive">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{parseError}</span>
        </div>
      )}
    </>
  );

  const renderPreview = () => (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <FileText className="w-4 h-4" />
          {fileName}
        </DialogTitle>
        <DialogDescription className="flex items-center gap-2 mt-1">
          {preset ? (
            <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-togi-violet/10 text-togi-violet text-xs font-medium">
              Detected: {preset.name}
              <button
                onClick={() => setPreset(null)}
                className="hover:opacity-70"
                title="Not this platform?"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          ) : (
            <span className="text-xs">Custom CSV — columns mapped by best-guess</span>
          )}
        </DialogDescription>
      </DialogHeader>

      <div className="mt-4 space-y-4">
        <div>
          <h4 className="text-sm font-medium mb-2">Column mapping</h4>
          <div className="grid grid-cols-[1fr_auto_1fr] gap-x-3 gap-y-2 items-center text-sm">
            {TOGI_FIELDS.map((f) => (
              <>
                <div key={`${f.key}-label`} className="text-foreground">
                  {f.label}
                  {f.required && <span className="text-destructive ml-0.5">*</span>}
                </div>
                <div key={`${f.key}-arrow`} className="text-muted-foreground">←</div>
                <div key={`${f.key}-sel`}>
                  <Select
                    value={mapping[f.key] ?? UNMAPPED}
                    onValueChange={(v) => {
                      setMapping((m) => {
                        const next = { ...m };
                        if (v === UNMAPPED) delete next[f.key];
                        else next[f.key] = v;
                        return next;
                      });
                    }}
                  >
                    <SelectTrigger className="h-8 text-xs">
                      <SelectValue placeholder="— Not mapped —" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value={UNMAPPED}>— Not mapped —</SelectItem>
                      {headers.map((h) => (
                        <SelectItem key={h} value={h}>{h}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </>
            ))}
          </div>
        </div>

        <div>
          <h4 className="text-sm font-medium mb-2">Preview (first 5 rows)</h4>
          <div className="rounded-md border border-border overflow-hidden">
            <table className="w-full text-xs">
              <thead className="bg-accent/5">
                <tr>
                  <th className="text-left px-2 py-1.5 font-medium">Title</th>
                  <th className="text-left px-2 py-1.5 font-medium">Due</th>
                  <th className="text-left px-2 py-1.5 font-medium">Priority</th>
                  <th className="text-left px-2 py-1.5 font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {normalizedRows.slice(0, 5).map((r, i) => (
                  <tr key={i} className={cn('border-t border-border', !r.title && 'opacity-50')}>
                    <td className="px-2 py-1.5 truncate max-w-[220px]">{r.title || <span className="italic text-muted-foreground">— missing —</span>}</td>
                    <td className="px-2 py-1.5 tabular-nums text-muted-foreground">
                      {r.dueDate ? new Date(r.dueDate).toLocaleDateString() : '—'}
                    </td>
                    <td className="px-2 py-1.5 tabular-nums">{r.priority}</td>
                    <td className="px-2 py-1.5 text-muted-foreground">{r.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="text-xs text-muted-foreground">
          {rawRows.length} rows detected · <span className="text-foreground font-medium">{rowsWithTitle.length}</span> with a valid title
          {unparseableDates > 0 && ` · ${unparseableDates} unparseable date${unparseableDates === 1 ? '' : 's'} (will import empty)`}
        </div>

        {!mapping.title && (
          <div className="flex items-center gap-2 text-xs text-destructive">
            <AlertCircle className="w-3.5 h-3.5" />
            Choose a column for Title before importing.
          </div>
        )}
      </div>

      <div className="mt-4 flex justify-between gap-2">
        <Button variant="outline" onClick={resetAll}>Back</Button>
        <Button disabled={!canImport} onClick={doImport}>
          Import {rowsWithTitle.length} task{rowsWithTitle.length === 1 ? '' : 's'}
        </Button>
      </div>
    </>
  );

  const renderImporting = () => (
    <>
      <DialogHeader>
        <DialogTitle>Importing…</DialogTitle>
      </DialogHeader>
      <div className="py-10 flex flex-col items-center gap-3 text-muted-foreground">
        <Loader2 className="w-8 h-8 animate-spin text-togi-violet" />
        <p className="text-sm">Creating {rowsWithTitle.length} tasks…</p>
      </div>
    </>
  );

  const renderDone = () => (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <CheckCircle2 className="w-5 h-5 text-emerald-500" />
          Import complete
        </DialogTitle>
        <DialogDescription>
          Imported {resultSummary?.imported ?? 0} task{(resultSummary?.imported ?? 0) === 1 ? '' : 's'}
          {resultSummary && resultSummary.skipped > 0 && ` · ${resultSummary.skipped} skipped`}
        </DialogDescription>
      </DialogHeader>
      {resultSummary && resultSummary.errors.length > 0 && (
        <div className="mt-3 max-h-40 overflow-y-auto text-xs space-y-1">
          {resultSummary.errors.slice(0, 20).map((e, i) => (
            <div key={i} className="flex items-start gap-2 text-muted-foreground">
              <AlertCircle className="w-3 h-3 shrink-0 mt-0.5" />
              Row {e.row + 2}: {e.error}
            </div>
          ))}
          {resultSummary.errors.length > 20 && (
            <p className="text-muted-foreground italic">…and {resultSummary.errors.length - 20} more</p>
          )}
        </div>
      )}
      <div className="mt-4 flex justify-end">
        <Button onClick={handleClose}>Done</Button>
      </div>
    </>
  );

  return (
    <Dialog open={open} onOpenChange={(v) => { if (!v) handleClose(); }}>
      <DialogContent className="max-w-2xl">
        {step === 'upload' && renderUpload()}
        {step === 'preview' && renderPreview()}
        {step === 'importing' && renderImporting()}
        {step === 'done' && renderDone()}
      </DialogContent>
    </Dialog>
  );
}
