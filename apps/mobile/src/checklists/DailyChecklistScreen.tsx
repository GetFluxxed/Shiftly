import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, Pressable, StyleSheet, View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { useFocusEffect } from 'expo-router';
import { ApiError } from '../api/client';
import { useSession } from '../session/SessionProvider';
import { useAppNavigation } from '../navigation/useAppNavigation';
import { usePageBack } from '../navigation/usePageBack';
import { useRememberedState } from '../restoration/WorkspaceProvider';
import { Body, Button, Card, Field, Heading, Loading, Notice, Screen, layout } from '../ui/components';
import { Text } from '../ui/Typography';
import { Sheet } from '../ui/Sheet';
import { colors, friendlyDate } from '../ui/theme';
import { useLoaderResource } from '../ui/useResource';
import { allowedChecklistRole, checklistStatus, completeChecklist, dateLabel, editableFields, loadChecklist, loadChecklistDay, localDate, prepareCompletion, prepareMutation,
  saveChecklist, tastingLimits, toggled, walkthroughKinds, walkthroughLabel, type Checklist, type ChecklistCompletion, type ChecklistDay,
  type ChecklistFields, type ChecklistMutation, type Walkthrough, type WalkthroughStatus } from './api';

export default function DailyChecklistScreen() {
  const { actor, revision, status, stores } = useSession();
  const nav = useAppNavigation();
  const [date, setDate] = useState(localDate);
  const today = useCallback(() => setDate(localDate()), []);
  useFocusEffect(today);
  useEffect(() => {
    const listener = AppState.addEventListener('change', state => { if (state === 'active') today(); });
    const timer = setInterval(today, 30_000);
    return () => { listener.remove(); clearInterval(timer); };
  }, [today]);
  const back = () => nav.back('/today');
  usePageBack(back);
  const allowed = status === 'ready' && allowedChecklistRole(actor?.role);
  return <Screen compact title="Checklists" eyebrow="Today"
    subtitle={stores.find(store => store.storeId === actor?.storeId)?.storeName}>
    <Button title={nav.parent('/today').label} icon="arrow-back" variant="quiet" onPress={back} />
    {allowed && actor ? <DailyWorkspace key={`${revision}:${actor.userId}:${actor.storeId}:${date}`}
      userId={actor.userId} storeId={actor.storeId} date={date} manager={actor.displayName || actor.username} />
      : <Card><Heading>Access is limited</Heading><Body>Daily walkthroughs are available to managers and owners.</Body></Card>}
  </Screen>;
}

function DailyWorkspace({ userId, storeId, date, manager }: { userId: number; storeId: number; date: string; manager: string }) {
  const { request } = useSession();
  const load = useCallback(() => loadChecklistDay(request, storeId, date, userId), [request, storeId, date, userId]);
  const resource = useLoaderResource(load);
  return resource.loading ? <Loading label="Getting your walkthroughs…" /> : resource.error ? <Card>
    <Notice message={resource.error} kind="error" /><Button title="Retry checklists" onPress={() => { void resource.refresh(); }} />
  </Card> : resource.data ? <ChecklistDayWorkspace initial={resource.data} manager={manager} /> : null;
}

function ChecklistDayWorkspace({ initial, manager }: { initial: ChecklistDay; manager: string }) {
  const [selected, setSelected] = useState<Walkthrough>('opening');
  const [statuses, setStatuses] = useState(initial.walkthroughs);
  const onRecord = useCallback((record: Checklist) => {
    const status = checklistStatus(record);
    setStatuses(previous => previous.map(item => item.walkthrough === status.walkthrough ? status : item));
  }, []);
  return <PeriodWorkspace key={selected} userId={initial.userId} storeId={initial.storeId} date={initial.date} walkthrough={selected}
    manager={manager} statuses={statuses} select={setSelected} onRecord={onRecord} />;
}

function WalkthroughSelector({ statuses, selected, select, disabled = false }: {
  statuses: WalkthroughStatus[]; selected: Walkthrough; select: (value: Walkthrough) => void; disabled?: boolean;
}) {
  const ordered = ([...walkthroughKinds, 'daily'] as const).flatMap(kind => statuses.filter(item => item.walkthrough === kind));
  return <View accessibilityRole="radiogroup" accessibilityLabel="Daily walkthrough" style={styles.selector}>
    {ordered.map(status => {
      const active = selected === status.walkthrough;
      const done = status.completedAt !== null;
      const label = walkthroughLabel(status.walkthrough);
      return <Pressable key={status.walkthrough} testID={`checklist-period-${status.walkthrough}`}
        accessibilityRole="radio" accessibilityLabel={label}
        accessibilityHint={done ? 'Completed' : `${status.checkedCount} of ${status.totalCount} checked`}
        accessibilityState={{ checked: active, disabled }} aria-checked={active} disabled={disabled}
        onPress={() => { if (!active && !disabled) select(status.walkthrough); }}
        style={({ pressed }) => [styles.selectorCard, status.walkthrough === 'daily' && styles.legacySelector,
          active && styles.selectorActive, disabled && styles.selectorDisabled, pressed && styles.pressed]}>
        <Text style={[styles.selectorLabel, active && styles.selectorLabelActive]}>{label}</Text>
        <View style={styles.selectorProgress}>
          {done ? <Ionicons name="checkmark-circle" size={15} color={active ? colors.onPrimary : colors.success} accessible={false} /> : null}
          <Text style={[styles.selectorCount, done && styles.selectorComplete, active && styles.selectorLabelActive]}>
            {done ? 'Done' : `${status.checkedCount}/${status.totalCount}`}
          </Text>
        </View>
      </Pressable>;
    })}
  </View>;
}

function PeriodWorkspace({ userId, storeId, date, walkthrough, manager, statuses, select, onRecord }: {
  userId: number; storeId: number; date: string; walkthrough: Walkthrough; manager: string;
  statuses: WalkthroughStatus[]; select: (value: Walkthrough) => void; onRecord: (record: Checklist) => void;
}) {
  const { request, busy: sessionBusy } = useSession();
  const load = useCallback(() => loadChecklist(request, storeId, date, userId, walkthrough), [request, storeId, date, userId, walkthrough]);
  const resource = useLoaderResource(load);
  useEffect(() => { if (resource.data) onRecord(resource.data); }, [resource.data, onRecord]);
  const selector = <WalkthroughSelector statuses={statuses} selected={walkthrough} select={select} disabled={sessionBusy} />;
  return resource.loading ? <>{selector}<Loading label="Getting your checklist…" /></> : resource.error ? <>
    {selector}<Card><Notice message={resource.error} kind="error" /><Button title="Retry checklist" onPress={() => { void resource.refresh(); }} /></Card>
  </> : resource.data ? <ChecklistContent key={resource.data.version} initial={resource.data} manager={manager}
    statuses={statuses} select={select} onRecord={onRecord} reload={() => { void resource.refresh(); }} /> : selector;
}

function ChecklistContent({ initial, manager, reload, statuses, select, onRecord }: {
  initial: Checklist; manager: string; reload: () => void; statuses: WalkthroughStatus[];
  select: (value: Walkthrough) => void; onRecord: (record: Checklist) => void;
}) {
  const { request, busy: sessionBusy } = useSession();
  const [record, setRecord] = useState(initial);
  const [expanded, setExpanded] = useState('store');
  const [pending, setPending] = useState<ChecklistMutation | null>(null);
  const [completionOpen, setCompletionOpen] = useState(false);
  const [completing, setCompleting] = useState<ChecklistCompletion | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [editor, setEditor, clearEditor] = useRememberedState('checklists.editor',
    { sectionId: '', ...editableFields(initial) }, `${initial.userId}:${initial.storeId}:${initial.date}:${initial.walkthrough}:${initial.version}`);
  const busy = useRef(false), mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const shown = pending ? { ...record, ...pending } : record;
  const completed = record.completedAt !== null;
  const locked = saving || Boolean(pending) || Boolean(completing) || conflict || sessionBusy || completed || completionOpen;
  const total = record.template.sections.reduce((sum, section) => sum + section.items.length, 0);
  const done = shown.checkedIds.length;
  const editSection = record.template.sections.find(section => section.id === editor.sectionId);
  const editing = !completed && editor.sectionId !== '';
  const canComplete = !locked && !editing && record.checkedIds.length === total;
  const switchLocked = saving || Boolean(pending) || Boolean(completing) || conflict || sessionBusy || completionOpen || editing;

  const send = async (mutation: ChecklistMutation) => {
    if (busy.current || sessionBusy || completed || completionOpen) return;
    if (localDate() !== record.date) { setError('A new day has started. Reopen Checklists to continue with today.'); return; }
    busy.current = true; setSaving(true); setPending(mutation); setError(null);
    try {
      const result = await saveChecklist(request, mutation, initial.userId);
      if (!mounted.current) return;
      setRecord(result); onRecord(result); setPending(null); clearEditor();
    } catch (failure) {
      if (!mounted.current) return;
      if (failure instanceof ApiError && failure.status === 409) {
        setPending(null); setConflict(true);
        setError('Your checklist changed on another device. Reload the latest version before continuing. Unsaved edits will be cleared.');
      } else if (failure instanceof ApiError && failure.status >= 400 && failure.status < 500) {
        setPending(null); setError(failure.message);
      } else {
        // Keep the exact request until its result is known; retry cannot duplicate the change.
        setError('Save not confirmed. Your change is still shown here. Retry when connected, or reload to see what was saved.');
      }
    } finally {
      busy.current = false;
      if (mounted.current) setSaving(false);
    }
  };
  const submitCompletion = async (completion: ChecklistCompletion) => {
    if (busy.current || sessionBusy || pending || completed || conflict) return;
    if (localDate() !== record.date) {
      setError('A new day has started. Reopen Checklists to continue with today.');
      return;
    }
    busy.current = true; setSaving(true); setCompleting(completion); setError(null);
    try {
      const result = await completeChecklist(request, completion, initial.userId);
      if (!mounted.current) return;
      setRecord(result); onRecord(result); setCompleting(null); setCompletionOpen(false); clearEditor();
    } catch (failure) {
      if (!mounted.current) return;
      if (failure instanceof ApiError && failure.status === 409) {
        setCompleting(null); setConflict(true);
        setError('Your checklist changed on another device. Reload the latest version before continuing.');
      } else if (failure instanceof ApiError && failure.status >= 400 && failure.status < 500) {
        setCompleting(null); setError(failure.message);
      } else {
        setError('Completion not confirmed. Retry completion when connected, or reload to see whether it was sent.');
      }
    } finally {
      busy.current = false;
      if (mounted.current) setSaving(false);
    }
  };
  const save = (fields: ChecklistFields) => {
    if (!locked && !busy.current) void send(prepareMutation(record, fields));
  };
  const beginEdit = (sectionId: string) => {
    if (locked) return;
    setEditor({ sectionId, ...editableFields(record), notes: { ...record.notes }, tastings: record.tastings.map(tasting => ({ ...tasting })) });
    setError(null);
  };
  const refresh = () => { if (!saving) { clearEditor(); setCompletionOpen(false); reload(); } };
  const recovery = <>
    <Notice message={error} kind="error" />
    {pending && !saving ? <Button title="Retry save" icon="cloud-upload-outline" onPress={() => { void send(pending); }} /> : null}
    {conflict || pending && !saving ? <Button title="Reload latest" variant="secondary" onPress={refresh} /> : null}
  </>;

  return <>
    <WalkthroughSelector statuses={statuses} selected={record.walkthrough} disabled={switchLocked}
      select={kind => { if (!busy.current && !switchLocked) select(kind); }} />
    <Card style={styles.summary}>
      <View style={styles.summaryTop}>
        <View style={layout.flex}><Heading>{walkthroughLabel(record.walkthrough)}{record.walkthrough === 'daily' ? '' : ' walkthrough'}</Heading><Text style={styles.date}>{dateLabel(record.date)}</Text></View>
        <Pressable accessibilityRole="button" accessibilityLabel="Refresh checklist" disabled={locked && !completed || editing || sessionBusy}
          accessibilityState={{ disabled: locked && !completed || editing || sessionBusy }} onPress={refresh} style={styles.iconButton}>
          <Ionicons name="refresh-outline" size={22} color={colors.primary} />
        </Pressable>
      </View>
      <View style={styles.summaryTop}><Text style={styles.manager}>{manager}</Text>
        {record.walkthrough === 'daily' && record.shift ? <Text style={styles.small}>{record.shift}</Text> : null}
      </View>
      <View style={styles.summaryTop} accessibilityLiveRegion="polite"><Text style={styles.progressText}>{done} of {total} complete</Text>
        <View style={styles.status} accessibilityLabel={completed ? 'Checklist completed' : saving ? 'Saving checklist' : pending || completing ? 'Save not confirmed' : record.version > 0 ? 'All changes saved' : 'Not started'}>
          <Ionicons name={saving || pending || completing ? 'cloud-upload-outline' : record.version > 0 ? 'checkmark-circle-outline' : 'ellipse-outline'}
            size={20} color={pending ? colors.accentStrong : colors.primary} />
          <Text style={styles.small}>{completed ? 'Completed' : saving ? 'Saving…' : pending || completing ? 'Not confirmed' : record.version > 0 ? 'Saved' : 'Not started'}</Text>
        </View>
      </View>
      <View accessibilityRole="progressbar" accessibilityValue={{ min: 0, max: total, now: done }} style={styles.track}>
        <View style={[styles.fill, { width: `${done / total * 100}%` }]} />
      </View>
      {completed ? <View style={styles.completedBanner}>
        <Ionicons name="checkmark-circle" size={22} color={colors.success} />
        <View style={layout.flex}><Text style={styles.completedTitle}>Sent to Reports</Text>
          <Text style={styles.small}>Completed {friendlyDate(record.completedAt!)} · Read only</Text></View>
      </View> : <Button title="Complete checklist" icon="checkmark-done-outline" disabled={!canComplete}
        onPress={() => { if (canComplete && !busy.current) { setError(null); setCompletionOpen(true); } }} />}
    </Card>
    {!editing && !completionOpen ? recovery : null}
    {record.template.sections.map((section, index) => {
      const open = expanded === section.id;
      const sectionDone = section.items.filter(item => shown.checkedIds.includes(item.id)).length;
      return <View key={section.id} style={styles.section}>
        <Pressable accessibilityRole="button" accessibilityLabel={section.title} accessibilityState={{ expanded: open }} aria-expanded={open}
          onPress={() => setExpanded(open ? '' : section.id)} style={styles.sectionHeader}>
          <View style={styles.number}><Text style={styles.numberText}>{index + 1}</Text></View>
          <Text style={styles.sectionTitle}>{section.title}</Text>
          {section.items.length ? <Text style={styles.small}>{sectionDone}/{section.items.length}</Text> : null}
          <Ionicons name={open ? 'chevron-up' : 'chevron-down'} size={18} color={colors.muted} />
        </Pressable>
        {open ? <View>
          {section.items.map(item => {
            const checked = shown.checkedIds.includes(item.id);
            return <Pressable key={item.id} testID={`checklist-${item.id}`} accessibilityRole="checkbox"
              accessibilityLabel={item.label} accessibilityState={{ checked, disabled: locked }} aria-checked={checked} disabled={locked}
              onPress={() => save(toggled(record, item.id))} style={({ pressed }) => [styles.checkRow, checked && styles.checkedRow, pressed && styles.pressed]}>
              <View style={[styles.checkbox, checked && styles.checkedBox]}>
                {checked ? <Ionicons name="checkmark" color={colors.onPrimary} size={17} /> : null}
              </View><Text style={[styles.itemText, checked && styles.checkedText]}>{item.label}</Text>
            </Pressable>;
          })}
          {section.noteFields.length || section.id === 'gelato' ? <View style={styles.notes}>
            {section.noteFields.map(field => shown.notes[field.id] ? <View key={field.id} style={styles.note}>
              <Text style={styles.noteTitle}>{field.label}</Text><Text style={styles.noteText}>{shown.notes[field.id]}</Text>
            </View> : null)}
            {section.id === 'gelato' ? shown.tastings.filter(tasting => tasting.flavor || tasting.consistency || tasting.notes).map((tasting, i) =>
              <View key={i} style={styles.note}><Text style={styles.noteTitle}>{tasting.flavor || `Flavor ${i + 1}`}</Text>
                <Text style={styles.noteText}>{[tasting.consistency, tasting.notes].filter(Boolean).join(' · ')}</Text></View>) : null}
            {!completed ? <Button title={section.id === 'gelato' ? 'Tasting log' : section.id === 'follow-up' ? 'Follow-up notes' : 'Notes'}
              icon="create-outline" variant="quiet" disabled={locked} onPress={() => beginEdit(section.id)} /> : null}
          </View> : null}
        </View> : null}
      </View>;
    })}
    {completionOpen && !completed ? <Sheet title="Complete checklist" closeLabel="Close completion confirmation"
      testID="checklist-completion" locked={saving || Boolean(completing)}
      onClose={() => { setCompletionOpen(false); setError(null); }}
      footer={<View style={layout.smallGap}>
        <Notice message={error} kind="error" />
        {completing && !saving ? <Button title="Retry completion" icon="cloud-upload-outline" disabled={sessionBusy}
          onPress={() => { void submitCompletion(completing); }} /> : null}
        {conflict || completing && !saving ? <Button title="Reload latest" variant="secondary" onPress={refresh} /> : null}
        {!completing && !conflict ? <Button title="Confirm completion" icon="checkmark-done-outline" loading={saving} disabled={saving || sessionBusy}
          onPress={() => { if (!busy.current) void submitCompletion(prepareCompletion(record)); }} /> : null}
        <Button title="Cancel" variant="quiet" disabled={saving || Boolean(completing)}
          onPress={() => { setCompletionOpen(false); if (!conflict) setError(null); }} />
      </View>}>
      <Body>All {total} items are saved and checked. Complete this walkthrough to send it and its notes to the Checklists report inbox.</Body>
      <Body>This walkthrough will be read only. You can still complete the other walkthroughs for today.</Body>
    </Sheet> : null}
    {editing ? <Sheet title={editor.sectionId === 'gelato' ? 'Three-flavor tasting' : editSection?.title || 'Notes'}
      testID="checklist-editor" closeLabel="Close checklist notes" locked={saving} onClose={() => { if (!pending) clearEditor(); }}
      footer={<View style={layout.smallGap}>
        {recovery}
        <Button title="Save" icon="checkmark-outline" loading={saving} disabled={locked}
          onPress={() => save({ ...editableFields(record), notes: editor.notes, tastings: editor.tastings })} />
        <Button title="Cancel" variant="quiet" disabled={saving || Boolean(pending)} onPress={clearEditor} />
      </View>}>
      {editSection?.noteFields.map(field => <Field key={field.id} label={field.label} multiline style={styles.noteInput}
        maxLength={2000} editable={!locked} value={editor.notes[field.id]}
        onChangeText={text => setEditor(value => ({ ...value, notes: { ...value.notes, [field.id]: text } }))} />)}
      {editor.sectionId === 'gelato' ? editor.tastings.map((tasting, i) => <View key={i} style={styles.tasting}>
        <Heading>Flavor {i + 1}</Heading>
        {record.template.tastingFields.map(field => <Field key={field.id} label={`${field.label} ${i + 1}`} value={tasting[field.id]}
          maxLength={tastingLimits[field.id]} editable={!locked} multiline={field.id === 'notes'} style={field.id === 'notes' ? styles.noteInput : undefined}
          onChangeText={text => setEditor(value => ({ ...value, tastings: value.tastings.map((entry, index) => index === i ? { ...entry, [field.id]: text } : entry) }))} />)}
      </View>) : null}
    </Sheet> : null}
  </>;
}

const styles = StyleSheet.create({
  summary: { padding: 18, gap: 12 }, summaryTop: { flexDirection: 'row', alignItems: 'center', gap: 10, justifyContent: 'space-between' },
  date: { color: colors.muted, fontSize: 14, marginTop: 5 }, manager: { color: colors.ink, fontSize: 14, flexShrink: 1 },
  iconButton: { minWidth: 44, minHeight: 44, justifyContent: 'center', alignItems: 'center', flexShrink: 0 },
  selector: { flexDirection: 'row', alignItems: 'stretch', flexWrap: 'wrap', width: '100%', gap: 6 },
  selectorCard: { flex: 1, minWidth: 0, minHeight: 60, borderRadius: 14, paddingHorizontal: 8, paddingVertical: 9,
    alignItems: 'center', justifyContent: 'center', gap: 4, backgroundColor: colors.card, borderWidth: 1, borderColor: colors.line },
  legacySelector: { flexBasis: '100%' },
  selectorActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  selectorDisabled: { opacity: 0.65 },
  selectorLabel: { color: colors.primary, fontSize: 14, fontWeight: '700', textAlign: 'center', flexShrink: 1 },
  selectorLabelActive: { color: colors.onPrimary },
  selectorProgress: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  selectorCount: { color: colors.muted, fontSize: 12, fontWeight: '600' },
  selectorComplete: { color: colors.success },
  progressText: { color: colors.primary, fontSize: 14, fontWeight: '600' }, status: { flexDirection: 'row', gap: 5, alignItems: 'center' },
  small: { color: colors.muted, fontSize: 13 }, track: { height: 5, borderRadius: 4, backgroundColor: colors.soft, overflow: 'hidden' },
  fill: { height: 5, backgroundColor: colors.accentStrong, borderRadius: 4 },
  section: { borderRadius: 16, borderWidth: 1, borderColor: colors.line, overflow: 'hidden', backgroundColor: colors.card },
  sectionHeader: { minHeight: 64, flexDirection: 'row', alignItems: 'center', gap: 10, padding: 14 },
  number: { width: 30, height: 30, borderRadius: 15, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.blush },
  numberText: { color: colors.primary, fontSize: 13, fontWeight: '600' }, sectionTitle: { flex: 1, color: colors.ink, fontSize: 16, fontWeight: '600' },
  checkRow: { minHeight: 56, flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 13, gap: 12,
    borderTopWidth: 1, borderTopColor: colors.line },
  checkedRow: { backgroundColor: colors.soft }, pressed: { backgroundColor: colors.blush },
  checkbox: { width: 23, height: 23, borderRadius: 7, borderWidth: 1.5, borderColor: colors.controlLine, alignItems: 'center', justifyContent: 'center' },
  checkedBox: { borderColor: colors.muted, backgroundColor: colors.muted },
  itemText: { flex: 1, color: colors.ink, fontSize: 15, lineHeight: 22 }, checkedText: { color: colors.muted, textDecorationLine: 'line-through' },
  notes: { padding: 12, borderTopWidth: 1, borderTopColor: colors.line, gap: 12 },
  note: { gap: 4, paddingHorizontal: 4 }, noteTitle: { color: colors.primary, fontWeight: '600', fontSize: 13 },
  noteText: { color: colors.muted, fontSize: 14, lineHeight: 21 }, noteInput: { minHeight: 100 },
  tasting: { gap: 12, paddingBottom: 18 },
  completedBanner: { flexDirection: 'row', gap: 8, alignItems: 'center', backgroundColor: colors.successPaper, padding: 10, borderRadius: 10 },
  completedTitle: { color: colors.success, fontWeight: '700', fontSize: 14 },
});
