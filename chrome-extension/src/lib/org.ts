/**
 * Derive a display "org" (company) from a counterparty email or bare domain — i.e.
 * "the org the mail is from". This is the reliable anchor signal: a commitment's
 * `dealName` is often a *person's* name (the synthesized deal is named after whoever
 * the context was first linked to — sometimes the user, sometimes one fixed contact),
 * so it must NOT be used as the org. The counterparty's email domain always reflects
 * the actual organization.
 *
 *   "priya.shah@acmerobotics.fake" -> "Acmerobotics"
 *   "nate.brooks@lumen-instruments.example" -> "Lumeninstruments"
 *   "vector-optics.com" -> "Vector Labs"
 *
 * Concatenated single-token domains can't be word-split (no dictionary), so they're
 * just title-cased. Returns '' for empty / "__internal__" sentinels so callers fall back.
 */
export function companyFromEmailOrDomain(emailOrDomain?: string | null): string {
  if (!emailOrDomain) return '';
  const raw = emailOrDomain.trim().toLowerCase();
  if (!raw || raw === '__internal__') return '';

  const at = raw.indexOf('@');
  let domain = at >= 0 ? raw.slice(at + 1) : raw;
  domain = domain.replace(/^(www|mail|smtp)\./, '');

  const parts = domain.split('.').filter(Boolean);
  if (parts.length === 0) return '';
  // Org label = the registrable label before the TLD (e.g. acmerobotics.fake -> acmerobotics).
  const label = parts.length >= 2 ? parts[parts.length - 2] : parts[0];

  return label
    .split(/[-_]+/)
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');
}
