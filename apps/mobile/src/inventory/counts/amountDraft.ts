import type { Package } from '../api';
import { shiftDecimal } from '../itemWeight';
import type { Entry, EntryAtom, SnapshotProduct } from './api';
import { entryTotal } from './measurements';

export type AmountDraft = { kind: 'case' | 'unit' | 'kg'; amount: string; reference: string };
export type AmountOption = { id: string; label: string; detail: string; package?: Package };
export type AmountSet = { container: AmountDraft; unit: AmountDraft; kg: AmountDraft };

export function amountActivePackages(product: SnapshotProduct) {
  return (product.packages || []).filter(item => item.active);
}

export function amountCaseOptions(product: SnapshotProduct): AmountOption[] {
  return amountActivePackages(product).filter(item => item.kind === 'case').map(item => ({
    id: item.id, label: item.name,
    detail: `${item.amount} ${product.baseUnit === 'each' ? 'items' : product.baseUnit}`, package: item,
  }));
}

function packageDetail(item: Package, product: SnapshotProduct) {
  const containedBy = amountActivePackages(product).find(candidate => candidate.kind === 'case'
    && candidate.containedPackageId === item.id && candidate.containedCount);
  if (containedBy?.containedCount) return `${containedBy.containedCount} ${item.name}${containedBy.containedCount === 1 ? '' : 's'} per ${containedBy.name}`;
  return `${item.amount} ${product.baseUnit === 'each' ? 'items' : product.baseUnit} per ${item.name}`;
}

export function amountUnitOptions(product: SnapshotProduct): AmountOption[] {
  const packages = amountActivePackages(product).filter(item => item.kind !== 'case');
  const options: AmountOption[] = packages.map(item => ({
    id: item.id, label: item.name,
    detail: packageDetail(item, product), package: item,
  }));
  if (product.containerAmount && !packages.some(item => item.amount === product.containerAmount)) {
    options.push({ id: 'container', label: 'Full container', detail: `${product.containerAmount} ${product.baseUnit === 'each' ? 'items' : product.baseUnit}` });
  }
  if (product.baseUnit === 'each') options.push({ id: 'each', label: 'Individual items', detail: '1 item' });
  return options;
}

export function amountContainerOptions(product: SnapshotProduct): AmountOption[] {
  const cases = amountCaseOptions(product);
  if (cases.length) return cases;
  const units = amountUnitOptions(product);
  const selected = units.find(option => option.package?.isDefault)
    || units.find(option => option.id === 'container')
    || units.find(option => option.package);
  if (selected) return [selected];
  if (product.containerAmount) return [{ id: 'container', label: 'Full container', detail: `${product.containerAmount} ${product.baseUnit === 'each' ? 'items' : product.baseUnit}` }];
  return [];
}

export function amountSetUnitOptions(product: SnapshotProduct): AmountOption[] {
  const options = amountUnitOptions(product);
  if (amountCaseOptions(product).length) return options;
  const containerIds = new Set(amountContainerOptions(product).map(option => option.id));
  return options.filter(option => !containerIds.has(option.id));
}

export function amountKgAvailable(product: SnapshotProduct) {
  return product.baseUnit === 'g' || product.baseUnit === 'kg' || (product.baseUnit === 'each' && !!product.weightPerEachKg);
}

export function preferredAmountUnit(product: SnapshotProduct): AmountOption | null {
  const options = amountUnitOptions(product);
  return options.find(item => item.package?.isDefault)
    || options.find(item => item.id === 'container')
    || options.find(item => item.package)
    || options.find(item => item.id === 'each')
    || options[0] || null;
}

export function blankAmountDraft(product: SnapshotProduct): AmountDraft {
  const container = amountContainerOptions(product)[0];
  if (container) return { kind: container.package?.kind === 'case' ? 'case' : 'unit', amount: '', reference: container.id };
  const unit = amountSetUnitOptions(product)[0];
  if (unit) return { kind: 'unit', amount: '', reference: unit.id };
  return { kind: 'kg', amount: '', reference: 'kg' };
}

export function blankAmountSet(product: SnapshotProduct): AmountSet {
  const container = amountContainerOptions(product)[0];
  const unit = amountSetUnitOptions(product)[0];
  return {
    container: { kind: container?.package?.kind === 'case' ? 'case' : 'unit', amount: '', reference: container?.id || 'unavailable:container' },
    unit: { kind: 'unit', amount: '', reference: unit?.id || 'unavailable:unit' },
    kg: { kind: 'kg', amount: '', reference: 'kg' },
  };
}

function amountField(row: AmountDraft, product: SnapshotProduct): keyof AmountSet {
  if (row.kind === 'kg') return 'kg';
  if (row.kind === 'case') return 'container';
  if (row.reference === 'unavailable:container') return 'container';
  if (row.reference === 'unavailable:unit') return 'unit';
  return amountContainerOptions(product).some(option => option.id === row.reference) ? 'container' : 'unit';
}

export function amountSetsFromDrafts(rows: AmountDraft[], product: SnapshotProduct): AmountSet[] | null {
  const ranks: Record<keyof AmountSet, number> = { container: 0, unit: 1, kg: 2 };
  const sets: AmountSet[] = [];
  let set = blankAmountSet(product);
  let occupied = new Set<keyof AmountSet>();
  let lastRank = -1;
  for (const row of rows) {
    const field = amountField(row, product);
    const rank = ranks[field];
    if (occupied.has(field) || rank < lastRank) {
      sets.push(set);
      if (sets.length >= 3) return null;
      set = blankAmountSet(product);
      occupied = new Set();
      lastRank = -1;
    }
    const blankUnavailable = row.amount.trim() === '' && row.reference.startsWith('unavailable:');
    if (!blankUnavailable) set[field] = row;
    occupied.add(field);
    lastRank = rank;
  }
  sets.push(set);
  return sets.length <= 3 ? sets : null;
}

export function amountDraftsFromSets(sets: AmountSet[]): AmountDraft[] {
  return sets.flatMap(set => [set.container, set.unit, set.kg]);
}

function partialDraft(amount: string, unit: string, product: SnapshotProduct): AmountDraft | null {
  if (unit === 'kg') return { kind: 'kg', amount, reference: 'kg' };
  if (unit === 'g') {
    const kg = shiftDecimal(amount, -3);
    return kg === null ? null : { kind: 'kg', amount: kg, reference: 'kg' };
  }
  if (unit === 'each' && product.baseUnit === 'each') return { kind: 'unit', amount, reference: 'each' };
  return null;
}

function decodeAtom(atom: EntryAtom, product: SnapshotProduct): AmountDraft[] | null {
  if (atom.mode === 'total') {
    const row = partialDraft(atom.amount, atom.unit, product);
    return row ? [row] : null;
  }
  if (atom.mode === 'containers') {
    if (!product.containerAmount) return null;
    const matching = amountActivePackages(product).find(item => item.kind !== 'case' && item.amount === product.containerAmount);
    const rows: AmountDraft[] = [{ kind: 'unit', amount: String(atom.fullContainers), reference: matching?.id || 'container' }];
    if (atom.partialAmount !== '0') {
      const partial = partialDraft(atom.partialAmount, atom.partialUnit, product);
      if (!partial) return null;
      rows.push(partial);
    }
    return rows;
  }
  const known = new Map(amountActivePackages(product).map(item => [item.id, item]));
  const rows: AmountDraft[] = [];
  for (const saved of atom.packages) {
    if (saved.count === 0 && atom.packages.length !== 1) continue;
    const option = known.get(saved.packageId);
    if (!option) return null;
    rows.push({ kind: option.kind === 'case' ? 'case' : 'unit', amount: String(saved.count), reference: option.id });
  }
  if (atom.partialAmount !== '0' || !rows.length) {
    const partial = partialDraft(atom.partialAmount, atom.partialUnit, product);
    if (!partial) return null;
    rows.push(partial);
  }
  return rows;
}

export function initialAmountDrafts(entry: Entry | null, product: SnapshotProduct): AmountDraft[] | null {
  if (!entry) return [blankAmountDraft(product)];
  const atoms = entry.mode === 'amounts' ? entry.amounts : [entry];
  const rows: AmountDraft[] = [];
  for (const atom of atoms) {
    const decoded = decodeAtom(atom, product);
    if (!decoded) return null;
    rows.push(...decoded);
    if (rows.length > 9) return null;
  }
  if (!rows.length) return null;
  const originalTotal = entryTotal(entry, product);
  const decodedTotal = entryTotal(amountsEntry(rows, product), product);
  return originalTotal !== null && decodedTotal === originalTotal ? rows : null;
}

function invalidPackage(reference: string, product: SnapshotProduct): EntryAtom {
  return { mode: 'packages', packages: [{ packageId: `invalid:${reference}`, count: Number.NaN }], partialAmount: '0', partialUnit: product.baseUnit };
}

export function amountsEntry(rows: AmountDraft[], product: SnapshotProduct): Entry {
  const packages = new Map(amountActivePackages(product).map(item => [item.id, item]));
  const atoms: EntryAtom[] = [];
  for (const row of rows) {
    const amount = row.amount.trim();
    if (!amount) continue;
    if (row.kind === 'kg') { atoms.push({ mode: 'total', amount, unit: 'kg' }); continue; }
    if (row.reference === 'each') {
      atoms.push(row.kind === 'unit' ? { mode: 'total', amount, unit: 'each' } : invalidPackage('each', product));
      continue;
    }
    if (row.reference === 'container') {
      atoms.push(row.kind === 'unit' ? {
        mode: 'containers',
        fullContainers: /^\d{1,7}$/.test(amount) && Number(amount) <= 1_000_000 ? Number(amount) : Number.NaN,
        partialAmount: '0', partialUnit: product.baseUnit,
      } : invalidPackage('container', product));
      continue;
    }
    const option = packages.get(row.reference);
    const matches = option && (row.kind === 'case' ? option.kind === 'case' : option.kind !== 'case');
    atoms.push({
      mode: 'packages',
      packages: [{
        packageId: matches ? option.id : `invalid:${row.reference}`,
        count: /^\d{1,7}$/.test(amount) && Number(amount) <= 1_000_000 ? Number(amount) : Number.NaN,
      }],
      partialAmount: '0', partialUnit: product.baseUnit,
    });
  }
  return { mode: 'amounts', amounts: atoms };
}
