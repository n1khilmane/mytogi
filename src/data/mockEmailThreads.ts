export interface EmailMessage {
  id: string;
  from: { name: string; email: string };
  to: { name: string; email: string }[];
  date: Date;
  subject: string;
  body: string;
  html?: string;
  isFromUser?: boolean;
}

export interface EmailThread {
  id: string;
  subject: string;
  messages: EmailMessage[];
}

export const mockEmailThreads: Record<string, EmailThread> = {
  'Re: Lab Equipment Inquiry': {
    id: 'thread-1',
    subject: 'Re: Lab Equipment Inquiry',
    messages: [
      {
        id: 'msg-1a',
        from: { name: 'Dr. Elena Martinez', email: 'e.martinez@bioresearch.edu' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }],
        date: new Date(Date.now() - 5 * 24 * 60 * 60 * 1000),
        subject: 'Lab Equipment Inquiry',
        body: 'Hi Alex,\n\nI\'m reaching out regarding the new chromatography systems your team showcased at the BioTech conference last month. Our lab is expanding and we\'re looking to upgrade our analytical capabilities.\n\nCould you send over the specs and pricing for the LC-4000 series? We\'d need 3 units for our new wing.\n\nBest,\nDr. Martinez',
      },
      {
        id: 'msg-1b',
        from: { name: 'Alex Johnson', email: 'alex.johnson@company.com' },
        to: [{ name: 'Dr. Elena Martinez', email: 'e.martinez@bioresearch.edu' }],
        date: new Date(Date.now() - 4 * 24 * 60 * 60 * 1000),
        subject: 'Re: Lab Equipment Inquiry',
        body: 'Hi Dr. Martinez,\n\nGreat to hear from you! I remember our conversation at the conference - glad the LC-4000 caught your eye.\n\nI\'ll put together a detailed proposal with specs, pricing, and volume discount options for 3 units. Should have it to you by end of week.\n\nWould you also be interested in our maintenance package? It includes annual calibration and priority support.\n\nBest regards,\nAlex',
        isFromUser: true,
      },
      {
        id: 'msg-1c',
        from: { name: 'Dr. Elena Martinez', email: 'e.martinez@bioresearch.edu' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }],
        date: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000),
        subject: 'Re: Lab Equipment Inquiry',
        body: 'Alex,\n\nYes, definitely include the maintenance package in the proposal. Our current vendor\'s support has been lacking.\n\nAlso - is there availability for an on-site demo? Our department head would like to see it in action before we commit.\n\nThanks,\nElena',
      },
    ],
  },
  'Merck Contract - Final Review': {
    id: 'thread-2',
    subject: 'Merck Contract - Final Review',
    messages: [
      {
        id: 'msg-2a',
        from: { name: 'David Park', email: 'd.park@merck.com' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }],
        date: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000),
        subject: 'Merck Contract - Final Review',
        body: 'Hi Alex,\n\nAttached is the final version of the supply agreement with the redlines from our legal team. Most changes are minor - just clarifications on delivery timelines and liability caps.\n\nPlease review and let us know if your side is aligned. We\'d like to get signatures by end of month.\n\nRegards,\nDavid Park\nProcurement, Merck',
      },
      {
        id: 'msg-2b',
        from: { name: 'Sarah Chen', email: 's.chen@company.com' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }, { name: 'David Park', email: 'd.park@merck.com' }],
        date: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000),
        subject: 'Re: Merck Contract - Final Review',
        body: 'Hi both,\n\nI\'ve reviewed the redlines. Everything looks reasonable except Section 4.2 on liability caps - I\'ve flagged a minor adjustment for Alex to review.\n\nAlex, can you take a look and confirm we\'re good to proceed?\n\nThanks,\nSarah Chen\nLegal',
      },
    ],
  },
  'Travel Request Approval': {
    id: 'thread-3',
    subject: 'Travel Request Approval',
    messages: [
      {
        id: 'msg-3a',
        from: { name: 'Alex Johnson', email: 'alex.johnson@company.com' },
        to: [{ name: 'Finance Team', email: 'finance@company.com' }],
        date: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000),
        subject: 'Travel Request - Boston Client Visit',
        body: 'Hi Finance,\n\nRequesting approval for a 2-day trip to Boston next week to visit the Genentech team. Details:\n\n- Dates: Feb 19-20\n- Flight: SFO to BOS (round trip)\n- Hotel: 1 night\n- Estimated total: $1,800\n\nThis is for the pricing discussion and lab tour they requested.\n\nThanks,\nAlex',
        isFromUser: true,
      },
      {
        id: 'msg-3b',
        from: { name: 'Lisa Wong', email: 'l.wong@company.com' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }],
        date: new Date(Date.now() - 18 * 60 * 60 * 1000),
        subject: 'Re: Travel Request Approval',
        body: 'Hi Alex,\n\nApproved! Please book through the company travel portal. Your cost center code is CC-4521.\n\nSafe travels,\nLisa Wong\nFinance',
      },
    ],
  },
  'Pricing Request - Genentech': {
    id: 'thread-4',
    subject: 'Pricing Request - Genentech',
    messages: [
      {
        id: 'msg-4a',
        from: { name: 'Rachel Kim', email: 'r.kim@genentech.com' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }],
        date: new Date(Date.now() - 5 * 24 * 60 * 60 * 1000),
        subject: 'Pricing Request - Genentech',
        body: 'Alex,\n\nFollowing up on our discussion. We need custom pricing for the following:\n\n1. 50x Assay Kits (Cat# AK-200)\n2. 10x Reagent Packs (Cat# RP-150)\n3. Annual service contract\n\nOur budget cycle closes end of Q1, so timing is important. Can you get us a quote this week?\n\nThanks,\nRachel Kim\nLab Operations, Genentech',
      },
      {
        id: 'msg-4b',
        from: { name: 'Alex Johnson', email: 'alex.johnson@company.com' },
        to: [{ name: 'Rachel Kim', email: 'r.kim@genentech.com' }],
        date: new Date(Date.now() - 4 * 24 * 60 * 60 * 1000),
        subject: 'Re: Pricing Request - Genentech',
        body: 'Hi Rachel,\n\nThanks for the details. I\'m working on the custom pricing now - just need to get sign-off from our finance team on the volume discount tier.\n\nI\'ll have the full quote to you by Thursday.\n\nBest,\nAlex',
        isFromUser: true,
      },
    ],
  },
  'Re: Contract Renewal': {
    id: 'thread-5',
    subject: 'Re: Contract Renewal',
    messages: [
      {
        id: 'msg-5a',
        from: { name: 'Alex Johnson', email: 'alex.johnson@company.com' },
        to: [{ name: 'James Miller', email: 'j.miller@pfizer.com' }],
        date: new Date(Date.now() - 7 * 24 * 60 * 60 * 1000),
        subject: 'Contract Renewal - 2026 Terms',
        body: 'Hi James,\n\nHope you\'re well. With our current agreement expiring in March, I wanted to start the renewal conversation early.\n\nI\'ve attached an updated proposal with the 2026 terms. Key changes include adjusted pricing for the expanded product line and a new SLA tier.\n\nLet me know when you\'d like to discuss.\n\nBest,\nAlex',
        isFromUser: true,
      },
      {
        id: 'msg-5b',
        from: { name: 'James Miller', email: 'j.miller@pfizer.com' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }],
        date: new Date(Date.now() - 5 * 24 * 60 * 60 * 1000),
        subject: 'Re: Contract Renewal',
        body: 'Alex,\n\nThanks for sending this over. I\'ve forwarded to our procurement team for review. Will circle back once they\'ve had a chance to look at the new terms.\n\nCheers,\nJames',
      },
    ],
  },
  'Sanofi RFP Submission Confirmation': {
    id: 'thread-6',
    subject: 'Sanofi RFP Submission Confirmation',
    messages: [
      {
        id: 'msg-6a',
        from: { name: 'Procurement Portal', email: 'noreply@sanofi-procurement.com' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }],
        date: new Date(Date.now() - 14 * 24 * 60 * 60 * 1000),
        subject: 'Sanofi RFP Submission Confirmation',
        body: 'Dear Alex Johnson,\n\nThis is to confirm that your RFP response (Ref: RFP-2026-0892) has been successfully submitted.\n\nTimeline:\n- Evaluation period: Feb 1 - Feb 21\n- Shortlist notification: Feb 24\n- Final selection: March 7\n\nPlease do not reply to this email. For questions, contact your Sanofi representative.\n\nRegards,\nSanofi Procurement',
      },
    ],
  },
  'Abbott Labs - Bulk Pricing Question': {
    id: 'thread-7',
    subject: 'Abbott Labs - Bulk Pricing Question',
    messages: [
      {
        id: 'msg-7a',
        from: { name: 'Tom Bradley', email: 't.bradley@abbott.com' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }],
        date: new Date(Date.now() - 3 * 60 * 60 * 1000),
        subject: 'Abbott Labs - Bulk Pricing Question',
        body: 'Hi Alex,\n\nQuick question - we\'re looking at increasing our order volume for Q2. If we commit to 200+ units of the ST-500 series, what kind of pricing can you offer?\n\nAlso, is there flexibility on payment terms? Net-60 would work better for our budget cycle.\n\nThanks,\nTom Bradley\nSupply Chain, Abbott',
      },
    ],
  },
  'Bayer NDA - Action Required': {
    id: 'thread-8',
    subject: 'Bayer NDA - Action Required',
    messages: [
      {
        id: 'msg-8a',
        from: { name: 'Karen Fischer', email: 'k.fischer@bayer.com' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }, { name: 'Sarah Chen', email: 's.chen@company.com' }],
        date: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000),
        subject: 'Bayer NDA - Action Required',
        body: 'Hi Alex and Sarah,\n\nAttached is the mutual NDA for the upcoming collaboration discussions. Our legal team has pre-approved this version.\n\nPlease review and return signed copies by Friday EOD. We need this in place before we can share the project specifications.\n\nBest regards,\nKaren Fischer\nBusiness Development, Bayer',
      },
      {
        id: 'msg-8b',
        from: { name: 'Sarah Chen', email: 's.chen@company.com' },
        to: [{ name: 'Alex Johnson', email: 'alex.johnson@company.com' }, { name: 'Karen Fischer', email: 'k.fischer@bayer.com' }],
        date: new Date(Date.now() - 1 * 24 * 60 * 60 * 1000),
        subject: 'Re: Bayer NDA - Action Required',
        body: 'Hi Karen,\n\nI\'ve reviewed the NDA - it\'s fairly standard. Alex, I just need your sign-off and we can send it back.\n\nOne minor note: I\'d suggest we add our standard data handling addendum. Karen, would that be acceptable on your end?\n\nThanks,\nSarah',
      },
    ],
  },
};
