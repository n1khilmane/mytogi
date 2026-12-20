import { useState } from 'react';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';

interface LinkEditorFormProps {
  initialLink?: string;
  initialLabel?: string;
  onSave: (link: string | undefined, linkLabel: string | undefined) => void;
  onCancel?: () => void;
  showRemove?: boolean;
}

const URL_PREFIX_RE = /^https?:\/\//i;

function normalizeUrl(raw: string): string | null {
  const v = raw.trim();
  if (!v) return null;
  if (/^(javascript|data|vbscript):/i.test(v)) return null;
  return URL_PREFIX_RE.test(v) ? v : `https://${v}`;
}

export function LinkEditorForm({
  initialLink,
  initialLabel,
  onSave,
  onCancel,
  showRemove,
}: LinkEditorFormProps) {
  const [url, setUrl] = useState(initialLink ?? '');
  const [label, setLabel] = useState(initialLabel ?? '');
  const [error, setError] = useState<string | null>(null);

  const handleSave = () => {
    const normalized = normalizeUrl(url);
    if (!normalized) {
      setError('Enter a valid URL');
      return;
    }
    onSave(normalized, label.trim() || undefined);
  };

  const handleRemove = () => {
    onSave(undefined, undefined);
  };

  return (
    <div className="flex flex-col gap-2">
      <p className="text-[12px] font-medium" style={{ color: '#475569' }}>Add link</p>
      <Input
        type="url"
        value={url}
        onChange={(e) => { setUrl(e.target.value); if (error) setError(null); }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); handleSave(); }
          if (e.key === 'Escape' && onCancel) onCancel();
        }}
        placeholder="https://app.hubspot.com/... or docs.gc..."
        className="h-8 text-[12px]"
        autoFocus
      />
      <Input
        type="text"
        value={label}
        onChange={(e) => setLabel(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); handleSave(); }
          if (e.key === 'Escape' && onCancel) onCancel();
        }}
        placeholder="Label (optional, e.g. HubSpot deal)"
        className="h-8 text-[12px]"
      />
      {error && (
        <p className="text-[11px]" style={{ color: '#EF4444' }}>{error}</p>
      )}
      <div className="flex items-center gap-2">
        <Button
          type="button"
          onClick={handleSave}
          size="sm"
          className="h-7 px-3 text-[12px]"
          style={{ backgroundColor: '#7C5CFC', color: 'white' }}
        >
          Save
        </Button>
        {showRemove && initialLink && (
          <Button
            type="button"
            onClick={handleRemove}
            size="sm"
            variant="ghost"
            className="h-7 px-2 text-[12px]"
            style={{ color: '#EF4444' }}
          >
            Remove
          </Button>
        )}
      </div>
    </div>
  );
}
