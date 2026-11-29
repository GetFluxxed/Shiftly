import React, { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { ApiError } from '@/src/api/client';
import { useRememberedState, useWorkspaceCheckpoint } from '@/src/restoration/WorkspaceProvider';
import { useSession } from '@/src/session/SessionProvider';
import { Sheet } from '@/src/ui/Sheet';
import { CompactAction } from '@/src/ui/CompactAction';
import { Text } from '@/src/ui/Typography';
import { Body, Button, EmptyState, Field, Notice, Pill, layout } from '@/src/ui/components';
import { colors, friendlyDate } from '@/src/ui/theme';
import { useTask } from '@/src/ui/useTask';

const shiftOptions = ['opening', 'midday', 'closing', 'other'] as const;
type Shift = (typeof shiftOptions)[number];

const uncertain = 'Submission could not be confirmed. Check the inbox or with your manager before sending again.';

export function ReportComposer({ onClose, onSent, returnLabel }: {
  onClose: () => void;
  onSent: () => void;
  returnLabel: string;
}) {
  const { actor, request, busy } = useSession();
  const task = useTask();
  const checkpoint = useWorkspaceCheckpoint();
  const [draft, setDraft, resetDraft] = useRememberedState('reports.composer', {
    shift: 'closing' as Shift,
    notes: '',
    pending: false,
  });
  const [receipt, setReceipt] = useState<{ date: string; status: string } | null>(null);
  const { shift, notes } = draft;
  const locked = task.pending;

  const close = () => {
    if (!locked) onClose();
  };
  const send = () => {
    void task.run(async () => {
      setDraft(value => ({ ...value, pending: true }));
      if (!await checkpoint()) {
        setDraft(value => ({ ...value, pending: false }));
        throw new Error('Your draft could not be saved on this device. Please try again before sending.');
      }
      try {
        const result = await request<{ date: string; status: string }>('/reports', {
          uncertainMessage: uncertain,
          method: 'POST',
          body: {
            employee: actor?.displayName || actor?.username || '',
            shift,
            notes,
          },
        });
        resetDraft();
        return result;
      } catch (failure) {
        if (failure instanceof ApiError && (failure.status === 400 || failure.status === 422)) {
          setDraft(value => ({ ...value, pending: false }));
        }
        throw failure;
      }
    }, result => {
      setReceipt(result);
      onSent();
    });
  };
  const discard = () => {
    resetDraft();
    setReceipt(null);
    task.setError(null);
  };
  const footer = receipt ? <View style={styles.footer}>
    <Button title="Write another report" variant="secondary" onPress={() => setReceipt(null)} />
    <Button title={returnLabel} onPress={close} />
  </View> : <View style={styles.footer}>
    <CompactAction label="Discard draft" title="Discard" icon="trash-outline" variant="quiet"
      disabled={locked || (!notes && shift === 'closing' && !draft.pending)} onPress={discard} />
    <Button title="Send shift report" icon="arrow-forward" onPress={send}
      loading={task.pending || busy} disabled={!notes.trim() || draft.pending} />
  </View>;

  return <Sheet title="Write a report" closeLabel="Close report writer" onClose={close}
    locked={locked} footer={footer} testID="report-composer-modal">
    {receipt ? <View style={layout.gap}>
      <EmptyState icon="checkmark-circle-outline" title="Report sent"
        description="Your briefing will appear in shift reports when ready." />
      <Pill label={receipt.status} />
      <Body muted>Sent {friendlyDate(receipt.date)}</Body>
    </View> : <View style={layout.gap}>
      <Body muted>Reporting as {actor?.displayName || actor?.username}</Body>
      <Text style={styles.label}>Which shift?</Text>
      <View style={layout.wrap} accessibilityRole="radiogroup" accessibilityLabel="Shift">
        {shiftOptions.map(option => <Pressable key={option} accessibilityRole="radio"
          accessibilityState={{ checked: shift === option, disabled: locked }} aria-checked={shift === option} accessibilityLabel={`${option} shift`}
          disabled={locked} onPress={() => setDraft(value => ({ ...value, shift: option }))}
          style={({ pressed }) => [styles.shift, shift === option && styles.shiftSelected, pressed && styles.pressed]}>
          <Text style={[styles.shiftText, shift === option && styles.shiftTextSelected]}>{option}</Text>
        </Pressable>)}
      </View>
      <Field label="Shift notes" value={notes}
        onChangeText={value => setDraft(current => ({ ...current, notes: value }))}
        multiline maxLength={2000} editable={!locked}
        placeholder="What went well? What needs attention? What's next?"
        hint={`${notes.length} / 2,000 characters`} />
      {draft.pending ? <Notice message={uncertain} kind="error" /> : null}
      <Notice message={task.error} kind="error" />
      {draft.pending ? <Button title="I checked reports — keep editing" variant="secondary" disabled={locked}
        onPress={() => { setDraft(value => ({ ...value, pending: false })); task.setError(null); }} /> : null}
    </View>}
  </Sheet>;
}

const styles = StyleSheet.create({
  label: { fontSize: 14, fontWeight: '600', color: colors.ink },
  shift: { minHeight: 44, paddingHorizontal: 12, paddingVertical: 10, justifyContent: 'center', borderWidth: 1,
    borderColor: colors.line, borderRadius: 24, backgroundColor: colors.card },
  shiftSelected: { backgroundColor: colors.primary, borderColor: colors.primary },
  shiftText: { color: colors.ink, fontSize: 14, lineHeight: 20, fontWeight: '600', textTransform: 'capitalize' },
  shiftTextSelected: { color: colors.white },
  footer: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'flex-end', gap: 10 },
  pressed: { opacity: 0.7 },
});
