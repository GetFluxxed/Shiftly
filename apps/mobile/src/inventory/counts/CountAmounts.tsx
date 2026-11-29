import React from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { Text, useFontsReady } from '@/src/ui/Typography';
import { colors, fonts } from '@/src/ui/theme';
import type { SnapshotProduct } from './api';
import {
  amountContainerOptions, amountDraftsFromSets, amountKgAvailable, amountSetUnitOptions,
  amountSetsFromDrafts, blankAmountSet, type AmountDraft, type AmountOption, type AmountSet,
} from './amountDraft';
export { amountsEntry, blankAmountDraft, initialAmountDrafts, type AmountDraft } from './amountDraft';

type SetField = keyof AmountSet;

export function CountAmounts({ rows, onChange, product, disabled }: {
  rows: AmountDraft[]; onChange: (rows: AmountDraft[]) => void; product: SnapshotProduct; disabled: boolean;
}) {
  const grouped = amountSetsFromDrafts(rows, product);
  if (!grouped) return <RawAmounts rows={rows} onChange={onChange} product={product} disabled={disabled} />;
  const sets = grouped;
  const update = (next: AmountSet[]) => onChange(amountDraftsFromSets(next));
  const setRow = (setIndex: number, field: SetField, row: AmountDraft) => update(sets.map((set, index) => index === setIndex ? { ...set, [field]: row } : set));
  return <View style={styles.list}>
    {sets.map((set, index) => <View key={index} style={styles.set}>
      <AmountRow label="Container" accessibilityLabel={`Container amount ${index + 1}`} row={set.container}
        options={amountContainerOptions(product)} unavailable="No container size is configured."
        decimal={false} disabled={disabled} onChange={row => setRow(index, 'container', row)} />
      <AmountRow label="Units" accessibilityLabel={`Units amount ${index + 1}`} row={set.unit}
        options={amountSetUnitOptions(product)} unavailable="No separate unit size is configured."
        decimal={set.unit.reference === 'each' && !!product.weightPerEachKg}
        disabled={disabled} onChange={row => setRow(index, 'unit', row)} />
      <AmountRow label="KG" accessibilityLabel={`KG amount ${index + 1}`} row={set.kg}
        options={amountKgAvailable(product) ? [{ id: 'kg', label: 'Measured weight', detail: 'Kilograms' }] : []}
        unavailable="Add an item weight to count in kg."
        decimal disabled={disabled} onChange={row => setRow(index, 'kg', row)} />
      {index > 0 ? <Pressable accessibilityRole="button" accessibilityLabel={`Remove amount ${index + 1}`}
        disabled={disabled} onPress={() => update(sets.filter((_, setIndex) => setIndex !== index))}
        style={({ pressed }) => [styles.remove, pressed && styles.pressed]}>
        <Ionicons name="close" size={18} color={colors.primary} />
        <Text style={styles.removeText}>Remove set</Text>
      </Pressable> : null}
    </View>)}
    {sets.length < 3 ? <Pressable accessibilityRole="button" accessibilityLabel="Add another amount"
      disabled={disabled} onPress={() => update([...sets, blankAmountSet(product)])}
      style={({ pressed }) => [styles.add, pressed && styles.pressed]}>
      <Ionicons name="add-circle-outline" size={20} color={colors.primary} />
      <Text style={styles.addText}>Add another amount</Text>
    </Pressable> : null}
  </View>;
}

function RawAmounts({ rows, onChange, product, disabled }: {
  rows: AmountDraft[]; onChange: (rows: AmountDraft[]) => void; product: SnapshotProduct; disabled: boolean;
}) {
  const fontsReady = useFontsReady();
  const packages = new Map((product.packages || []).map(item => [item.id, item]));
  const reference = (row: AmountDraft) => row.kind === 'kg' ? 'Kilograms'
    : row.reference === 'each' ? 'Individual items'
      : row.reference === 'container' ? 'Full container'
        : packages.get(row.reference)?.name || 'Saved reference';
  return <View style={styles.list}>
    <View style={styles.fallback}><Text style={styles.fallbackTitle}>Saved amount details</Text>
      <Text style={styles.caption}>These saved amounts cannot be combined into three standard sets. Their original order is preserved.</Text></View>
    {rows.map((row, index) => <View key={index} style={styles.amountRow}>
      <View style={styles.copy}><Text style={styles.label}>{row.kind === 'case' ? 'Container' : row.kind === 'kg' ? 'KG' : 'Units'}</Text>
        <Text style={styles.caption}>{reference(row)}</Text></View>
      <TextInput accessibilityLabel={`Saved amount ${index + 1}`} accessibilityState={{ disabled }} value={row.amount}
        onChangeText={amount => onChange(rows.map((saved, rowIndex) => rowIndex === index ? { ...saved, amount } : saved))}
        keyboardType={row.kind === 'kg' || row.reference === 'each' && !!product.weightPerEachKg ? 'decimal-pad' : 'number-pad'}
        maxLength={25} editable={!disabled} placeholder="0" placeholderTextColor={colors.muted} selectionColor={colors.accentStrong}
        style={[styles.input, { fontFamily: fontsReady ? fonts.body : undefined }]} />
      {rows.length > 1 ? <Pressable accessibilityRole="button" accessibilityLabel={`Remove saved amount ${index + 1}`}
        disabled={disabled} onPress={() => onChange(rows.filter((_, rowIndex) => rowIndex !== index))} style={styles.rawRemove}>
        <Ionicons name="close" size={18} color={colors.primary} />
      </Pressable> : null}
    </View>)}
  </View>;
}

function AmountRow({ label, accessibilityLabel, row, options, unavailable, decimal, disabled, onChange }: {
  label: string; accessibilityLabel: string; row: AmountDraft; options: AmountOption[]; unavailable: string;
  decimal: boolean; disabled: boolean; onChange: (row: AmountDraft) => void;
}) {
  const fontsReady = useFontsReady();
  const selected = options.find(option => option.id === row.reference);
  const available = options.length > 0 || row.amount.trim() !== '';
  const choose = (option: AmountOption) => onChange({
    kind: label === 'Container' && option.package?.kind === 'case' ? 'case' : label === 'KG' ? 'kg' : 'unit',
    amount: row.amount,
    reference: option.id,
  });
  return <View style={[styles.amountRow, !available && styles.unavailable]}>
    <View style={styles.copy}>
      <Text style={styles.label}>{label}:</Text>
      {label !== 'KG' || !selected ? <Text style={styles.caption}>{selected ? label === 'Container' && selected.package?.kind !== 'case' ? selected.detail : `${selected.label} · ${selected.detail}` : unavailable}</Text> : null}
    </View>
    <TextInput accessibilityLabel={accessibilityLabel} value={row.amount}
      accessibilityState={{ disabled: disabled || !available }}
      onChangeText={amount => onChange({ ...row, amount })} keyboardType={decimal ? 'decimal-pad' : 'number-pad'} maxLength={25}
      editable={!disabled && available} placeholder="0" placeholderTextColor={colors.muted}
      selectionColor={colors.accentStrong}
      style={[styles.input, { fontFamily: fontsReady ? fonts.body : undefined }]} />
    {options.length > 1 ? <View accessibilityRole="radiogroup" accessibilityLabel={`${label} reference`} style={styles.options}>
      {options.map(option => <Pressable key={option.id} accessibilityRole="radio" accessibilityLabel={`${option.label} for ${accessibilityLabel}`}
        accessibilityState={{ checked: row.reference === option.id, disabled }} aria-checked={row.reference === option.id}
        disabled={disabled} onPress={() => choose(option)} style={[styles.option, row.reference === option.id && styles.optionSelected]}>
        <Text style={styles.optionName}>{option.label}</Text><Text style={styles.optionDetail}>{option.detail}</Text>
      </Pressable>)}
    </View> : null}
  </View>;
}

const styles = StyleSheet.create({
  list: { gap: 10 }, set: { gap: 6 },
  amountRow: { minHeight: 58, flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8, paddingHorizontal: 8, paddingVertical: 6, borderWidth: 1, borderColor: colors.controlLine, borderRadius: 10, backgroundColor: colors.card },
  unavailable: { backgroundColor: colors.soft, opacity: 0.7 }, copy: { flex: 1, minWidth: 130 }, label: { color: colors.ink, fontSize: 14, fontWeight: '700' },
  caption: { color: colors.muted, fontSize: 12, lineHeight: 16, marginTop: 2 }, input: { width: 82, minHeight: 44, paddingHorizontal: 8, paddingVertical: 8, borderWidth: 1, borderColor: colors.controlLine, borderRadius: 9, color: colors.ink, backgroundColor: colors.paper, fontSize: 16, textAlign: 'right' },
  options: { width: '100%', gap: 4 }, option: { minHeight: 44, paddingHorizontal: 9, paddingVertical: 6, borderRadius: 8, justifyContent: 'center' },
  optionSelected: { backgroundColor: colors.blush }, optionName: { color: colors.ink, fontSize: 13, fontWeight: '600' }, optionDetail: { color: colors.muted, fontSize: 11 },
  fallback: { padding: 10, gap: 3, borderRadius: 10, backgroundColor: colors.soft }, fallbackTitle: { color: colors.ink, fontSize: 14, fontWeight: '700' },
  rawRemove: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  remove: { minHeight: 44, alignSelf: 'flex-end', flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 8 }, removeText: { color: colors.primary, fontSize: 13, fontWeight: '600' },
  add: { minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 7 }, addText: { color: colors.primary, fontSize: 14, fontWeight: '700' }, pressed: { opacity: 0.7 },
});
