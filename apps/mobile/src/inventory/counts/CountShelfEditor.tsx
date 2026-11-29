import React from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, View, useWindowDimensions } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Body, Button, Field, Heading, Loading, Notice } from '@/src/ui/components';
import { Text } from '@/src/ui/Typography';
import { colors } from '@/src/ui/theme';
import { ApiError } from '@/src/api/client';
import { useInventory } from '../shared';
import type { Shelf } from '../api';
import { useCounts } from './shared';
import type { Count, CountLine } from './api';

export function CountShelfEditor({ count, line, onClose, onUncertainClose, onReload, onSaved, closeRequest }: {
  count: Count; line: CountLine; onClose: () => void;
  onUncertainClose: () => void;
  onReload: () => Promise<void>;
  onSaved: (result: { count: Count; line: CountLine }) => void | Promise<void>;
  closeRequest: React.RefObject<() => void>;
}) {
  const inventory = useInventory(); const counts = useCounts();
  const insets = useSafeAreaInsets(); const { height } = useWindowDimensions();
  const [shelves, setShelves] = React.useState<Shelf[]>([]), [query, setQuery] = React.useState('');
  const [cursor, setCursor] = React.useState<string | null>(null);
  const [selected, setSelected] = React.useState<string | null>(null), [loading, setLoading] = React.useState(true);
  const [attemptedShelf, setAttemptedShelf] = React.useState<string | null>(null), [stale, setStale] = React.useState(false);
  const [saving, setSaving] = React.useState(false), [error, setError] = React.useState<string | null>(null);
  const mounted = React.useRef(true);
  React.useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const load = React.useCallback(async (after = '', append = false) => {
    setLoading(true); setError(null);
    try { const page = await inventory.api.shelves(after); if (!mounted.current) return; setShelves(value => append ? [...value, ...page.items.filter(item => !value.some(saved => saved.id === item.id))] : page.items); setCursor(page.nextCursor); }
    catch (failure) { if (mounted.current) setError(failure instanceof Error ? failure.message : 'Shelves could not be loaded.'); }
    finally { if (mounted.current) setLoading(false); }
  }, [inventory.api]);
  React.useEffect(() => { void load(); }, [load]);
  const close = React.useCallback(() => { if (!saving) (attemptedShelf === null ? onClose : onUncertainClose)(); }, [attemptedShelf, onClose, onUncertainClose, saving]);
  React.useLayoutEffect(() => { closeRequest.current = saving ? () => undefined : close; return () => { closeRequest.current = () => undefined; }; }, [close, closeRequest, saving]);
  const save = async () => { if (!selected || saving || (attemptedShelf !== null && attemptedShelf !== selected)) return; setAttemptedShelf(selected); setSaving(true); setError(null); try { await onSaved(await counts.api.assignShelf(count, line, selected, counts.identity)); } catch (failure) { setError(failure instanceof Error ? failure.message : 'The shelf could not be assigned.'); setStale(failure instanceof ApiError && failure.code === 'stale_record'); } finally { setSaving(false); } };
  const matching = shelves.filter(shelf => shelf.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
    .sort((left, right) => left.name.localeCompare(right.name, undefined, { numeric: true, sensitivity: 'base' }));
  return <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : 'height'} style={[styles.dialog, { maxHeight: Math.max(0, height - insets.top - 12), paddingBottom: insets.bottom }]}>
    <View style={styles.header}><View style={styles.title}><Heading>Assign shelf</Heading><Body muted>{line.name}</Body></View><Pressable accessibilityRole="button" accessibilityLabel="Close shelf picker" disabled={saving} onPress={close} style={styles.close}><Ionicons name="close" size={24} color={saving ? colors.muted : colors.primary} /></Pressable></View>
    <ScrollView style={styles.scroll} contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
      <Notice message={error} kind="error" />
      <Field label="Find a shelf" value={query} onChangeText={setQuery} editable={!saving} />
      {loading ? <Loading label="Loading shelves…" /> : matching.length ? matching.map(shelf => <Pressable key={shelf.id} accessibilityRole="radio" accessibilityLabel={shelf.name} aria-checked={selected === shelf.id} accessibilityState={{ checked: selected === shelf.id, disabled: saving || attemptedShelf !== null }} disabled={saving || attemptedShelf !== null} onPress={() => setSelected(shelf.id)} style={[styles.option, selected === shelf.id && styles.selected]}><Ionicons name={selected === shelf.id ? 'checkmark-circle' : 'ellipse-outline'} size={22} color={colors.primary} /><Text style={styles.optionText}>{shelf.name}</Text></Pressable>) : <Body muted>No matching shelves.</Body>}
      {error && attemptedShelf === null ? <Button title="Retry shelves" variant="secondary" disabled={saving || loading} onPress={() => { void load(); }} /> : null}
      {cursor ? <Button title="Load more shelves" variant="quiet" loading={loading} disabled={saving} onPress={() => { void load(cursor, true); }} /> : null}
      {stale ? <Button title="Reload count entry" variant="secondary" disabled={saving} onPress={() => { void onReload(); }} /> : null}
    </ScrollView>
    <View style={styles.footer}><Button title="Cancel" variant="quiet" disabled={saving} onPress={close} /><Button title={attemptedShelf ? 'Retry assignment' : 'Assign shelf'} loading={saving} disabled={!selected || stale} onPress={() => { void save(); }} /></View>
  </KeyboardAvoidingView>;
}
const styles = StyleSheet.create({ dialog: { width: '100%', maxWidth: 600, backgroundColor: colors.paper, borderWidth: 1, borderColor: colors.line, borderRadius: 24, overflow: 'hidden' }, header: { minHeight: 68, paddingLeft: 18, paddingRight: 10, paddingVertical: 8, flexDirection: 'row', alignItems: 'center', backgroundColor: colors.card, borderBottomWidth: 1, borderBottomColor: colors.line }, title: { flex: 1, minWidth: 0 }, close: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center' }, scroll: { flexShrink: 1 }, content: { padding: 18, gap: 10 }, option: { minHeight: 48, borderWidth: 1, borderColor: colors.controlLine, borderRadius: 12, paddingHorizontal: 12, flexDirection: 'row', alignItems: 'center', gap: 10 }, selected: { backgroundColor: colors.blush, borderColor: colors.accentStrong }, optionText: { flex: 1, color: colors.ink, fontSize: 16, fontWeight: '600' }, footer: { flexShrink: 0, padding: 12, flexDirection: 'row', justifyContent: 'flex-end', gap: 8, backgroundColor: colors.card, borderTopWidth: 1, borderTopColor: colors.line } });
