// Public privacy policy — linked from the Chrome Web Store listing and the Google
// OAuth consent screen. Must describe what the backend actually stores; see
// docs/CHROME_WEB_STORE_PUBLISHING.md "Privacy fact-check" before editing claims.
// Values below are the published ones; change them here (no env indirection) when the policy changes.

import { Link } from 'react-router-dom';
import { Card } from '@/components/ui/card';

const COMPANY = 'Togi';
const SUPPORT_EMAIL = 'support@togi.example';
const EFFECTIVE_DATE = '28 September 2026';
const RETENTION_POLICY =
  'We keep your account data for as long as your account is active; when you ask us to delete your account we remove all of it within 30 days. Email-derived content expires on a fixed schedule: AI request and response text after 30 days (only stored if you opt in to prompt capture in your settings; the log entry without text is kept), meeting transcripts after 7 days, rejected or sent follow-up drafts after 30 days, and agent chat history after 30 days.';

const H = ({ children }: { children: React.ReactNode }) => (
  <h2 className="mt-8 text-lg font-semibold text-foreground">{children}</h2>
);

export default function Privacy() {
  // Same ground, card and logo tile as Login so the public pages read as one product.
  return (
    <main className="min-h-screen bg-gradient-to-br from-togi-violet/10 via-background to-togi-sky/10 px-4 py-10">
      <Card className="mx-auto max-w-3xl">
      <article className="p-6 text-sm leading-relaxed text-muted-foreground sm:p-10">
        <Link to="/" className="mb-6 inline-flex items-center gap-2">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-gradient-to-br from-togi-violet to-togi-sky text-lg font-bold text-white">T</span>
          <span className="font-semibold text-foreground">Togi</span>
        </Link>
        <h1 className="text-2xl font-bold text-foreground">Togi Privacy Policy</h1>
        <p className="mt-1 text-xs">Effective {EFFECTIVE_DATE}</p>

        <p className="mt-6">
          Togi ({COMPANY}) is a Gmail sidebar extension and web dashboard that finds commitments and
          follow-ups in your email and meetings so nothing slips. This policy explains what data Togi
          accesses, what it keeps, where it goes, and how to delete it.
        </p>

        <H>Data we access</H>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li><strong>Google account</strong>: your email address and name, to identify your account.</li>
          <li>
            <strong>Gmail</strong>: message and thread IDs, subject, sender and recipient addresses, dates,
            and message text. Message text is read to detect commitments and to check whether a
            commitment has been completed.
          </li>
          <li>
            <strong>Google Calendar</strong> (read-only): event titles, times, attendees and descriptions or
            notes, to link meetings to deals and detect meeting-related commitments.
          </li>
          <li><strong>Gmail drafts</strong>: with your permission Togi creates follow-up drafts in your mailbox. It never sends email on its own.</li>
          <li><strong>HubSpot</strong> (optional, only if you connect it): your HubSpot contacts, looked up by email domain.</li>
          <li><strong>In the extension</strong>: your Togi sign-in token and a short list of threads you recently replied to, stored locally in Chrome.</li>
        </ul>

        <H>How we use it</H>
        <p className="mt-2">
          To extract commitments, "waiting on" items and follow-ups, summarise threads, draft follow-up
          emails you can edit, and improve detection accuracy. With your consent, our team may review stored AI inputs
          and outputs to fix detection errors. We do not use your data for advertising, and we do not sell it.
        </p>

        <H>Where it goes</H>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li><strong>Togi servers</strong> (hosted on DigitalOcean), which store your account and the items below.</li>
          <li><strong>Google Gemini</strong> (Google's AI API), which receives message and meeting text to extract commitments. Google's handling of API inputs is governed by Google's terms.</li>
          <li><strong>InboxSDK</strong>, the framework the extension is built on, may receive error diagnostics from the extension. It does not receive your email content.</li>
          <li><strong>HubSpot</strong>, only if you connected it: Togi looks up your HubSpot contacts by email domain to link threads to known accounts, so HubSpot receives the email domains of people you correspond with.</li>
        </ul>
        <p className="mt-2">All transfers use TLS. No other third parties receive your data.</p>

        <H>What we store</H>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>Your account, Google OAuth tokens, and settings.</li>
          <li>Detected commitments and follow-ups, including short excerpts of the source message, the sender, subject and thread ID.</li>
          <li>Thread summaries and participant lists written by the AI.</li>
          <li>Follow-up drafts the AI generated for you and your edits to them.</li>
          <li>Calendar event descriptions and notes, used to detect meeting-related commitments.</li>
          <li>AI request and response logs, which can include the text of a message or meeting (up to 32 KB per request), kept so we can review and correct detection mistakes.</li>
          <li>Processing records: which message and thread IDs were scanned, with subject and sender.</li>
          <li>Contact profiles built from your mail (name, email, company, title, inferred role and sentiment), an org chart if you upload one, and the feedback you give on suggestions.</li>
        </ul>
        <p className="mt-2">Togi does not store your full mailbox. Messages that are filtered out before AI processing (calendar notifications, newsletters and similar) are recorded by ID, subject and sender only. Messages sent to the AI are kept in the request logs described above.</p>

        <H>Retention</H>
        <p className="mt-2">{RETENTION_POLICY}</p>

        <H>Deleting your data</H>
        <p className="mt-2">
          Email <a className="underline" href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a> from your
          Togi account address and we will delete your account and all stored data within 30 days. You
          can revoke Togi's Google access at any time at{' '}
          <a className="underline" href="https://myaccount.google.com/permissions" target="_blank" rel="noreferrer">
            myaccount.google.com/permissions
          </a>
          . Uninstalling the extension removes the token stored in Chrome.
        </p>

        <H>Google API Services User Data Policy</H>
        <p className="mt-2">
          Togi's use and transfer to any other app of information received from Google APIs will adhere to
          the{' '}
          <a className="underline" href="https://developers.google.com/terms/api-services-user-data-policy" target="_blank" rel="noreferrer">
            Google API Services User Data Policy
          </a>
          , including the Limited Use requirements. In particular, Google user data is used only to
          provide and improve the features described above, is not transferred to others except as
          needed to provide those features or comply with law, is not used for advertising, and is not
          read by humans except with your consent, for security or abuse investigation, to comply with
          law, or in aggregated and anonymised form.
        </p>

        <H>Changes</H>
        <p className="mt-2">We will update this page and the effective date above when the policy changes. Material changes are announced by email.</p>

        <H>Contact</H>
        <p className="mt-2">
          {COMPANY} · <a className="underline" href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>
        </p>
      </article>
      </Card>
    </main>
  );
}
