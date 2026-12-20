export interface DraftCommitment {
  id: string;
  title: string;
  addedAt: Date;
  /** Fields that are already filled */
  filledFields: {
    deal?: { label: string; value: string };
    deadline?: string;
    context?: string;
  };
  /** Fields still missing */
  missingFields: ('deal' | 'deadline' | 'context')[];
  /** Whether the commitment involves a customer / external party */
  isCustomerFacing?: boolean;
  /** Whether temporal language was detected in the source text */
  hasTemporalLanguage?: boolean;
  /** Whether the commitment involves an external stakeholder */
  hasExternalParty?: boolean;
}

