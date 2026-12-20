/**
 * Every modal the sidebar can open, plus the "Task added" toast (rollout 06 P3 —
 * extracted from Sidebar.tsx, behaviour unchanged). Pure mounting: the state and the
 * handlers live in Sidebar and arrive as props under their original names.
 */
import { createPortal } from 'react-dom';
import type { AgendaItem, BackendCommitment, DismissPayload } from '../lib/api';
import { dismissCommitment, reportFalseNegative } from '../lib/api';
import { getDialogOverlayMount } from '../lib/dialogOverlay';
import { AddTaskDialog, type AddCommitmentFields } from './AddTaskDialog';
import { DismissReasonDialog } from './DismissReasonDialog';
import { FalseNegativeDialog } from './FalseNegativeDialog';
import { RedetectThreadDialog } from './RedetectThreadDialog';
import { ReorderWheel } from './ReorderWheel';
import { PositionChooser } from './cards/PlacementTray';
import { Modal } from './ui/Modal';
import { SelectEmailDialog } from './SelectEmailDialog';
import { WaitingOnAddDialog, type WaitingOnAddFields } from './WaitingOnAddDialog';

/** The open commitment whose completing email the user is picking. threadId: the
 *  commitment's own thread when it isn't the open one (feed / § WOO cards). */
export interface MissedCompletionTarget { id: string; title: string; threadId?: string | null }
/** "Add & place…": the just-added task awaiting an agenda position. */
export interface PlacingState { taskId: string; title: string; agenda: AgendaItem[] }
export interface DismissingWoo { id: string; title: string; project?: string | null; owner?: string | null }

interface Props {
  messageId: string | null;
  threadId: string | null;
  missedCompletionFor: MissedCompletionTarget | null;
  setMissedCompletionFor: (v: MissedCompletionTarget | null) => void;
  handleMissedCompletionSelect: (commitmentId: string, gmailMessageId: string) => Promise<void>;
  addingTask: boolean;
  setAddingTask: (v: boolean) => void;
  manualCp: { name: string; email: string } | null;
  setManualCp: (v: { name: string; email: string } | null) => void;
  handleManualAdd: (fields: AddCommitmentFields, place: boolean) => Promise<void>;
  placing: PlacingState | null;
  setPlacing: (v: PlacingState | null) => void;
  handlePlaceConfirm: (position: number) => Promise<void>;
  showRedetectPicker: boolean;
  setShowRedetectPicker: (v: boolean) => void;
  handleMultiRedetect: (ids: string[]) => Promise<void>;
  showWOODialog: boolean;
  setShowWOODialog: (v: boolean) => void;
  handleWOOAdd: (fields: WaitingOnAddFields) => Promise<void>;
  wooDefaultDue: string;
  dismissingWoo: DismissingWoo | null;
  setDismissingWoo: (v: DismissingWoo | null) => void;
  setDismissedWaiting: (update: (prev: Set<string>) => Set<string>) => void;
  removeFromFeed: (id: string) => void;
  dismissingClosureSug: { id: string; title: string } | null;
  setDismissingClosureSug: (v: { id: string; title: string } | null) => void;
  handleClosureDismiss: (recordId: string, payload?: DismissPayload) => Promise<void>;
  showWOOFalseNegDialog: boolean;
  setShowWOOFalseNegDialog: (v: boolean) => void;
  addedToast: boolean;
  /** v14 "Edit" on a suggested card → the add dialog in edit mode. */
  editingCommitment: BackendCommitment | null;
  setEditingCommitment: (v: BackendCommitment | null) => void;
  handleEditSubmit: (fields: AddCommitmentFields) => Promise<void>;
  /** v14: the manual "Add & place…" chooser replaces the drag-to-rank ReorderWheel. */
  uiV14: boolean;
}

export function SidebarDialogs({
  messageId, threadId,
  missedCompletionFor, setMissedCompletionFor, handleMissedCompletionSelect,
  addingTask, setAddingTask, manualCp, setManualCp, handleManualAdd,
  placing, setPlacing, handlePlaceConfirm,
  showRedetectPicker, setShowRedetectPicker, handleMultiRedetect,
  showWOODialog, setShowWOODialog, handleWOOAdd, wooDefaultDue,
  dismissingWoo, setDismissingWoo, setDismissedWaiting, removeFromFeed,
  dismissingClosureSug, setDismissingClosureSug, handleClosureDismiss,
  showWOOFalseNegDialog, setShowWOOFalseNegDialog, addedToast,
  editingCommitment, setEditingCommitment, handleEditSubmit, uiV14,
}: Props) {
  return (
    <>
      {editingCommitment && (
        <AddTaskDialog
          mode="edit"
          initial={{
            title: editingCommitment.title,
            description: editingCommitment.description,
            estimatedMinutes: editingCommitment.estimatedMinutes,
            dueDate: editingCommitment.suggestedDueDate ?? null,
            reminderDate: editingCommitment.reminderDate ?? null,
            link: editingCommitment.link ?? null,
            notes: editingCommitment.notes ?? null,
          }}
          onCancel={() => setEditingCommitment(null)}
          onSubmit={(fields) => handleEditSubmit(fields)}
        />
      )}
      {missedCompletionFor && (missedCompletionFor.threadId || threadId) && (
        <SelectEmailDialog
          threadId={(missedCompletionFor.threadId || threadId) as string}
          commitmentTitle={missedCompletionFor.title}
          onCancel={() => setMissedCompletionFor(null)}
          onSelect={(gmailMessageId) => handleMissedCompletionSelect(missedCompletionFor.id, gmailMessageId)}
        />
      )}
      {addingTask && (
        <AddTaskDialog
          defaultCounterpartyName={manualCp?.name}
          defaultCounterpartyEmail={manualCp?.email}
          onCancel={() => { setAddingTask(false); setManualCp(null); }}
          onSubmit={handleManualAdd}
        />
      )}
      {placing && uiV14 && (
        <Modal title="Choose position" subtitle={placing.title} onClose={() => setPlacing(null)} width={340} bodyStyle={{ paddingBottom: 12 }}>
          <PositionChooser
            standalone
            dashed={false}
            agenda={placing.agenda}
            current={null}
            title={placing.title}
            busy={false}
            confirmLabel="Place as"
            onConfirm={(k) => { void handlePlaceConfirm(k); }}
            onClose={() => setPlacing(null)}
          />
        </Modal>
      )}
      {placing && !uiV14 && (
        <ReorderWheel
          agenda={placing.agenda}
          commitmentTitle={placing.title}
          onConfirm={handlePlaceConfirm}
          onCancel={() => setPlacing(null)}
        />
      )}
      {showRedetectPicker && threadId && (
        <RedetectThreadDialog
          threadId={threadId}
          currentMessageId={messageId}
          onCancel={() => setShowRedetectPicker(false)}
          onSubmit={handleMultiRedetect}
        />
      )}
      {showWOODialog && (
        <WaitingOnAddDialog
          onSubmit={handleWOOAdd}
          onCancel={() => { setShowWOODialog(false); setManualCp(null); }}
          defaultCounterpartyName={manualCp?.name}
          defaultCounterpartyEmail={manualCp?.email}
          defaultDueDate={wooDefaultDue}
          threadId={threadId}
          defaultMessageId={messageId}
        />
      )}
      {dismissingWoo && (
        <DismissReasonDialog
          variant="woo"
          suggestionTitle={dismissingWoo.title}
          defaultProject={dismissingWoo.project}
          defaultOwner={dismissingWoo.owner}
          onCancel={() => setDismissingWoo(null)}
          onSubmit={async (payload) => {
            const id = dismissingWoo.id;
            setDismissedWaiting((s) => new Set(s).add(id));
            setDismissingWoo(null);
            try { await dismissCommitment(id, payload); } catch { /* best-effort */ }
            removeFromFeed(id); // dismissed WOO leaves the feed — apply locally
          }}
        />
      )}
      {dismissingClosureSug && (
        <DismissReasonDialog
          variant="closure-suggestion"
          suggestionTitle={dismissingClosureSug.title}
          onCancel={() => setDismissingClosureSug(null)}
          onSubmit={async (payload) => {
            const id = dismissingClosureSug.id;
            setDismissingClosureSug(null);
            await handleClosureDismiss(id, payload);
          }}
        />
      )}
      {showWOOFalseNegDialog && messageId && (
        <FalseNegativeDialog
          onCancel={() => setShowWOOFalseNegDialog(false)}
          onSubmit={async (reasonCategory, reasonText) => {
            await reportFalseNegative({ gmailMessageId: messageId, reasonCategory, reasonText, pipeline: 'counterparty_v1' });
            setShowWOOFalseNegDialog(false);
          }}
        />
      )}
      {addedToast &&
        createPortal(
          <div
            style={{
              position: 'fixed',
              top: 16,
              left: '50%',
              transform: 'translateX(-50%)',
              background: '#111827',
              color: 'white',
              padding: '8px 14px',
              borderRadius: 6,
              fontSize: 12,
              fontWeight: 500,
              boxShadow: '0 4px 14px rgba(0,0,0,0.25)',
              zIndex: 10001,
              pointerEvents: 'none',
              whiteSpace: 'nowrap',
            }}
          >
            Task added — view in the Togi app
          </div>,
          getDialogOverlayMount() ?? document.body
        )}
    </>
  );
}
