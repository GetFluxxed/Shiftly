import type { Entry, EntryAtom, SnapshotProduct } from './api';

function scaled(value: string, places = 6): bigint | null {
  if (!new RegExp(`^\\d{1,9}(?:\\.\\d{1,${places}})?$`).test(value)) return null;
  const [whole, fraction = ''] = value.split('.');
  return BigInt(whole!) * 1_000_000_000n + BigInt(fraction.padEnd(9, '0'));
}
function scaledPackage(value: string): bigint | null {
  if (!/^\d{1,15}(?:\.\d{1,9})?$/.test(value)) return null;
  const [whole, fraction = ''] = value.split('.'); return BigInt(whole!) * 1_000_000_000n + BigInt(fraction.padEnd(9, '0'));
}
function scaledKg(value: string): bigint | null {
  if (!/^\d{1,24}(?:\.\d{1,9})?$/.test(value)) return null;
  const [whole, fraction = ''] = value.split('.'); return BigInt(whole!) * 1_000_000_000n + BigInt(fraction.padEnd(9, '0'));
}
function convert(value: bigint, from: string, to: string): bigint | null {
  if (from === to) return to === 'each' && value % 1_000_000_000n ? null : value;
  if (from === 'g' && to === 'kg') return value % 1_000n === 0n ? value / 1_000n : null;
  if (from === 'kg' && to === 'g') return value * 1_000n;
  return null;
}
function format(value: bigint): string {
  const fraction = (value % 1_000_000_000n).toString().padStart(9, '0').replace(/0+$/, '');
  return `${value / 1_000_000_000n}${fraction ? '.' + fraction : ''}`;
}
function formatKg(value: bigint): string | null {
  const result = format(value);
  return /^\d{1,24}(?:\.\d{1,9})?$/.test(result) ? result : null;
}
function divideRounded(value: bigint, divisor: bigint): bigint | null {
  if (divisor <= 0n) return null;
  const numerator = value * 1_000_000_000n;
  const result = (numerator + divisor / 2n) / divisor;
  return value > 0n && result === 0n ? null : result;
}
function massKg(value: bigint, unit: string): bigint | null {
  if (unit === 'kg') return value;
  if (unit === 'g') { const result = (value + 500n) / 1_000n; return value > 0n && result === 0n ? null : result; }
  return null;
}
function weightedEach(value: bigint, unit: string, product: SnapshotProduct): bigint | null {
  const weight = product.weightPerEachKg ? scaledPackage(product.weightPerEachKg) : null;
  if (!weight) return null;
  const kg = massKg(value, unit);
  return kg === null ? null : divideRounded(kg, weight);
}
function atomTotal(entry: EntryAtom, product: SnapshotProduct): string | null {
  let total: bigint | null;
  if (entry.mode === 'total') {
    const amount = scaled(entry.amount, product.baseUnit === 'each' && product.weightPerEachKg ? 9 : 6); if (amount === null) return null;
    total = product.baseUnit === 'each' && product.weightPerEachKg && entry.unit === 'each' ? amount
      : product.baseUnit === 'each' && entry.unit !== 'each' ? weightedEach(amount, entry.unit, product) : convert(amount, entry.unit, product.baseUnit);
  } else if (entry.mode === 'containers') {
    if (!Number.isInteger(entry.fullContainers) || entry.fullContainers < 0 || entry.fullContainers > 1_000_000 || product.containerAmount === null) return null;
    const container = scaledPackage(product.containerAmount), partial = scaled(entry.partialAmount, product.baseUnit === 'each' && product.weightPerEachKg ? 9 : 6);
    if (container === null || partial === null) return null;
    const converted = product.baseUnit === 'each' && product.weightPerEachKg && entry.partialUnit === 'each' ? partial
      : product.baseUnit === 'each' && entry.partialUnit !== 'each' ? weightedEach(partial, entry.partialUnit, product) : convert(partial, entry.partialUnit, product.baseUnit); if (converted === null) return null;
    total = container * BigInt(entry.fullContainers) + converted;
  } else {
    const known = new Map((product.packages || []).map(item => [item.id, item]));
    total = 0n;
    const seen = new Set<string>();
    for (const row of entry.packages) {
      const item = known.get(row.packageId);
      if (!item || !item.active || seen.has(row.packageId) || !Number.isInteger(row.count) || row.count < 0 || row.count > 1_000_000) return null;
      const amount = scaledPackage(item.amount); if (amount === null) return null;
      seen.add(row.packageId); total += amount * BigInt(row.count);
    }
    const partial = scaled(entry.partialAmount, product.baseUnit === 'each' && product.weightPerEachKg ? 9 : 6); if (partial === null) return null;
    const converted = product.baseUnit === 'each' && product.weightPerEachKg && entry.partialUnit === 'each' ? partial
      : product.baseUnit === 'each' && entry.partialUnit !== 'each' ? weightedEach(partial, entry.partialUnit, product) : convert(partial, entry.partialUnit, product.baseUnit); if (converted === null) return null;
    total += converted;
  }
  if (total === null || total > 999_999_999_999_999_999_999_999n) return null;
  return format(total);
}
export function entryAtoms(entry: Entry): EntryAtom[] {
  if (entry.mode !== 'amounts') return [entry];
  if (entry.amounts.length < 1 || entry.amounts.length > 9 || entry.amounts.some(atom => !['total', 'containers', 'packages'].includes(atom.mode))) return [];
  return entry.amounts;
}
export function entryTotal(entry: Entry, product: SnapshotProduct): string | null {
  const atoms = entryAtoms(entry); if (!atoms.length) return null;
  let total = 0n;
  for (const atom of atoms) { const amount = atomTotal(atom, product), scaledAmount = amount === null ? null : scaledPackage(amount); if (scaledAmount === null) return null; total += scaledAmount; }
  return total > 999_999_999_999_999_999_999_999n ? null : format(total);
}
function atomKgTotal(entry: EntryAtom, product: SnapshotProduct): string | null {
  if (product.baseUnit !== 'each' || !product.weightPerEachKg) return null;
  const weight = scaledPackage(product.weightPerEachKg); if (!weight) return null;
  if (entry.mode === 'total' && entry.unit !== 'each') {
    const amount = scaled(entry.amount, 9); if (amount === null) return null;
    const kg = massKg(amount, entry.unit); return kg === null ? null : formatKg(kg);
  }
  if (entry.mode === 'containers') {
    if (!Number.isInteger(entry.fullContainers) || product.containerAmount === null) return null;
    const container = scaledPackage(product.containerAmount), partial = scaled(entry.partialAmount, 9);
    if (container === null || partial === null) return null;
    const partialKg = entry.partialUnit === 'each'
      ? (partial * weight + 500_000_000n) / 1_000_000_000n : massKg(partial, entry.partialUnit);
    if (partialKg === null) return null;
    return formatKg((container * BigInt(entry.fullContainers) * weight + 500_000_000n) / 1_000_000_000n + partialKg);
  }
  if (entry.mode === 'packages') {
    const known = new Map((product.packages || []).map(item => [item.id, item])); let each = 0n;
    for (const row of entry.packages) { const item = known.get(row.packageId), amount = item && scaledPackage(item.amount); if (!item?.active || amount === null || amount === undefined || !Number.isInteger(row.count)) return null; each += amount * BigInt(row.count); }
    const partial = scaled(entry.partialAmount, 9); if (partial === null) return null;
    const partialKg = entry.partialUnit === 'each' ? (partial * weight + 500_000_000n) / 1_000_000_000n : massKg(partial, entry.partialUnit);
    if (partialKg === null) return null;
    return formatKg((each * weight + 500_000_000n) / 1_000_000_000n + partialKg);
  }
  const each = atomTotal(entry, product); if (each === null) return null;
  const count = scaledPackage(each); return count === null ? null : formatKg((count * weight + 500_000_000n) / 1_000_000_000n);
}
export function entryKgTotal(entry: Entry, product: SnapshotProduct): string | null {
  if (product.baseUnit !== 'each' || !product.weightPerEachKg) return null;
  if (entryTotal(entry, product) === null) return null;
  const atoms = entryAtoms(entry); if (!atoms.length) return null;
  let total = 0n;
  for (const atom of atoms) { const amount = atomKgTotal(atom, product), scaledAmount = amount === null ? null : scaledKg(amount); if (scaledAmount === null) return null; total += scaledAmount; }
  return formatKg(total);
}
export function quantityLabel(amount: string | null, unit: string) { return amount === null ? 'Not counted' : `${amount} ${unit === 'each' ? 'items' : unit}`; }
export function weightedQuantityLabel(quantity: string | null, quantityKg: string | null | undefined, product: SnapshotProduct) {
  if (product.baseUnit === 'each' && product.weightPerEachKg && quantityKg !== null && quantityKg !== undefined) return `${quantityKg} kg`;
  return quantityLabel(quantity, product.baseUnit);
}
function atomLabel(entry: EntryAtom, product: SnapshotProduct) {
  if (!entry) return 'Not counted';
  if (entry.mode === 'total') return `Measured total: ${quantityLabel(entry.amount, entry.unit)}`;
  if (entry.mode === 'containers') return `${entry.fullContainers} full × ${quantityLabel(product.containerAmount, product.baseUnit)} + ${quantityLabel(entry.partialAmount, entry.partialUnit)} net partial`;
  const known = new Map((product.packages || []).map(item => [item.id, item]));
  const packages = entry.packages.filter(item => item.count > 0).map(item => { const saved = known.get(item.packageId); const source = saved?.labelAmount && saved.labelUnit ? `${saved.labelAmount} ${saved.labelUnit === 'lb' ? 'lbs' : saved.labelUnit}${saved.labelUnit === product.baseUnit ? '' : ` = ${quantityLabel(saved.amount, product.baseUnit)}`}` : saved ? quantityLabel(saved.amount, product.baseUnit) : ''; return `${item.count} × ${saved?.name || 'saved package'}${source ? ` [${source}]` : ''}`; }).join(' + ');
  const partial = `${quantityLabel(entry.partialAmount, entry.partialUnit)} loose`;
  return packages ? `${packages} + ${partial}` : partial;
}
export function entryLabel(entry: Entry | null, product: SnapshotProduct) {
  if (!entry) return 'Not counted';
  return entryAtoms(entry).map(atom => atomLabel(atom, product)).join(' + ');
}
