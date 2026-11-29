import assert from 'node:assert/strict';
import test from 'node:test';
import {
  amountContainerOptions, amountDraftsFromSets, amountSetUnitOptions, amountSetsFromDrafts,
  amountsEntry, blankAmountDraft, blankAmountSet, initialAmountDrafts, type AmountDraft,
} from '../src/inventory/counts/amountDraft';
import { entryKgTotal, entryTotal } from '../src/inventory/counts/measurements';
import type { Entry, SnapshotProduct } from '../src/inventory/counts/api';

const productId = '11111111-1111-4111-8111-111111111111';
const sleeveId = '22222222-2222-4222-8222-222222222222';
const caseId = '33333333-3333-4333-8333-333333333333';
const product: SnapshotProduct = { productId, name: 'Cups', sku: 'C-1', baseUnit: 'each', containerAmount: '12', weightPerEachKg: '0.1', packages: [
  { id: sleeveId, productId, name: 'Sleeve', amount: '12', kind: 'container', active: true, version: 1, isDefault: true, containedPackageId: null, containedCount: null, barcodes: [] },
  { id: caseId, productId, name: 'Case', amount: '120', kind: 'case', active: true, version: 1, isDefault: false, containedPackageId: null, containedCount: null, barcodes: [] },
] };

test('blank drafts prefer the configured container and encode ordered rows', () => {
  assert.deepEqual(blankAmountDraft(product), { kind: 'case', amount: '', reference: caseId });
  assert.deepEqual(blankAmountDraft({ ...product, packages: product.packages!.map(item => ({ ...item, isDefault: false })) }), { kind: 'case', amount: '', reference: caseId });
  const rows: AmountDraft[] = [{ kind: 'case', amount: '2', reference: caseId }, { kind: 'unit', amount: '3.5', reference: 'each' }, { kind: 'kg', amount: '0.25', reference: 'kg' }];
  const entry = amountsEntry(rows, product);
  assert.equal(entry.mode, 'amounts');
  assert.equal(entryTotal(entry, product), '246');
  assert.deepEqual(initialAmountDrafts(entry, product), rows);
});

test('ordered atoms group into at most three fixed sets and flatten without reordering saved values', () => {
  const rows: AmountDraft[] = [
    { kind: 'case', amount: '1', reference: caseId }, { kind: 'unit', amount: '2', reference: sleeveId }, { kind: 'kg', amount: '0.3', reference: 'kg' },
    { kind: 'case', amount: '4', reference: caseId }, { kind: 'unit', amount: '5', reference: 'each' }, { kind: 'kg', amount: '0.6', reference: 'kg' },
    { kind: 'case', amount: '7', reference: caseId }, { kind: 'unit', amount: '8', reference: sleeveId }, { kind: 'kg', amount: '0.9', reference: 'kg' },
  ];
  const sets = amountSetsFromDrafts(rows, product);
  assert.equal(sets?.length, 3);
  assert.deepEqual(amountDraftsFromSets(sets!), rows);
  assert.equal(initialAmountDrafts(amountsEntry(rows, product), product)?.length, 9);
});

test('without a case the default package is the container and individual items remain units', () => {
  const withoutCase = { ...product, packages: product.packages!.filter(item => item.kind !== 'case') };
  assert.deepEqual(amountContainerOptions(withoutCase).map(option => option.id), [sleeveId]);
  assert.deepEqual(amountSetUnitOptions(withoutCase).map(option => option.id), ['each']);
  const oldDraft: AmountDraft[] = [{ kind: 'unit', amount: '2', reference: sleeveId }, { kind: 'kg', amount: '0.5', reference: 'kg' }];
  const sets = amountSetsFromDrafts(oldDraft, withoutCase);
  assert.equal(sets?.length, 1);
  assert.equal(sets?.[0]?.container.amount, '2');
  assert.equal(sets?.[0]?.kg.amount, '0.5');
});

test('products without package references keep individual units and reject unknown saved references', () => {
  const bare = { ...product, containerAmount: null, weightPerEachKg: null, packages: [] };
  assert.deepEqual(amountContainerOptions(bare), []);
  assert.deepEqual(amountSetUnitOptions(bare).map(option => option.id), ['each']);
  assert.deepEqual(blankAmountDraft(bare), { kind: 'unit', amount: '', reference: 'each' });
  const missing: Entry = { mode: 'amounts', amounts: [{ mode: 'packages', packages: [{ packageId: sleeveId, count: 1 }], partialAmount: '0', partialUnit: 'each' }] };
  assert.equal(initialAmountDrafts(missing, bare), null);
});

test('unavailable placeholders remain in one set through edits, reopen, and three sets', () => {
  const each = { ...product, containerAmount: null, weightPerEachKg: null, packages: [] };
  const mass = { ...each, baseUnit: 'kg' as const };
  for (const item of [each, mass]) {
    const sets = [blankAmountSet(item), blankAmountSet(item), blankAmountSet(item)];
    sets[0]!.unit.amount = item.baseUnit === 'each' ? '2' : '';
    sets[0]!.kg.amount = item.baseUnit === 'kg' ? '2.5' : '';
    sets[2]!.kg.amount = item.baseUnit === 'kg' ? '1.25' : '';
    const rows = amountDraftsFromSets(sets);
    const reopened = amountSetsFromDrafts(rows, item);
    assert.equal(reopened?.length, 3);
    assert.deepEqual(amountDraftsFromSets(reopened!), rows);
  }
});

test('blank unavailable fields adopt new references without losing captured amounts', () => {
  const bare = { ...product, containerAmount: null, packages: [] };
  const captured = blankAmountSet(bare);
  captured.kg.amount = '0.75';
  const withContainer = { ...bare, containerAmount: '12' };
  const rebased = amountSetsFromDrafts(amountDraftsFromSets([captured]), withContainer);
  assert.equal(rebased?.length, 1);
  assert.equal(rebased?.[0]?.container.reference, 'container');
  assert.equal(rebased?.[0]?.kg.amount, '0.75');

  const caseOnly = { ...product, baseUnit: 'kg' as const, containerAmount: null, packages: [product.packages![1]!] };
  const missingUnit = blankAmountSet(caseOnly);
  missingUnit.kg.amount = '1.25';
  const withUnit = { ...caseOnly, packages: [product.packages![1]!, product.packages![0]!] };
  const adopted = amountSetsFromDrafts(amountDraftsFromSets([missingUnit]), withUnit);
  assert.equal(adopted?.length, 1);
  assert.equal(adopted?.[0]?.unit.reference, sleeveId);
  assert.equal(adopted?.[0]?.kg.amount, '1.25');
});

test('blank optional rows are ignored while all blank rows remain invalid', () => {
  const entry = amountsEntry([{ kind: 'unit', amount: '2', reference: sleeveId }, { kind: 'kg', amount: '', reference: 'kg' }], product);
  assert.equal(entry.mode === 'amounts' ? entry.amounts.length : 0, 1);
  const empty = amountsEntry([blankAmountDraft(product)], product);
  assert.deepEqual(empty, { mode: 'amounts', amounts: [] });
  assert.equal(entryTotal(empty, product), null);
});

test('weighted kg rows retain nine-place entered mass', () => {
  const entry = amountsEntry([{ kind: 'kg', amount: '0.000000001', reference: 'kg' }], product);
  assert.equal(entryTotal(entry, product), '0.00000001');
  assert.equal(entryKgTotal(entry, product), '0.000000001');
});

test('nonblank invalid counts and mismatched references are never dropped', () => {
  for (const row of [{ kind: 'case', amount: '1.5', reference: caseId }, { kind: 'unit', amount: '1000001', reference: sleeveId }, { kind: 'case', amount: '1', reference: sleeveId }] as AmountDraft[]) {
    const entry = amountsEntry([row], product);
    assert.equal(entry.mode === 'amounts' ? entry.amounts.length : 0, 1);
    assert.equal(entryTotal(entry, product), null);
  }
});

test('legacy package and partial components decode without losing order', () => {
  const legacy: Entry = { mode: 'packages', packages: [{ packageId: caseId, count: 2 }, { packageId: sleeveId, count: 3 }], partialAmount: '250', partialUnit: 'g' };
  assert.deepEqual(initialAmountDrafts(legacy, product), [
    { kind: 'case', amount: '2', reference: caseId }, { kind: 'unit', amount: '3', reference: sleeveId }, { kind: 'kg', amount: '0.25', reference: 'kg' },
  ]);
});

test('saved zero package rows and duplicate container references remain stable', () => {
  const zero: Entry = { mode: 'amounts', amounts: [{ mode: 'packages', packages: [{ packageId: sleeveId, count: 0 }], partialAmount: '0', partialUnit: 'each' }] };
  assert.deepEqual(initialAmountDrafts(zero, product), [{ kind: 'unit', amount: '0', reference: sleeveId }]);
  const container: Entry = { mode: 'containers', fullContainers: 2, partialAmount: '0', partialUnit: 'each' };
  assert.deepEqual(initialAmountDrafts(container, product), [{ kind: 'unit', amount: '2', reference: sleeveId }]);
});

test('legacy gram entries fall back when kg conversion cannot round-trip exactly', () => {
  const entry: Entry = { mode: 'total', amount: '0.0000006', unit: 'g' };
  assert.equal(entryTotal(entry, product), '0.00000001');
  assert.equal(initialAmountDrafts(entry, product), null);
});

test('legacy entries needing more than three sets preserve raw rows for the visible fallback', () => {
  const fourthId = '44444444-4444-4444-8444-444444444444';
  const fifthId = '55555555-5555-4555-8555-555555555555';
  const sixthId = '66666666-6666-4666-8666-666666666666';
  const expanded = { ...product, packages: [...product.packages!,
    { ...product.packages![0]!, id: fourthId, name: 'Tray' },
    { ...product.packages![0]!, id: fifthId, name: 'Pack' },
    { ...product.packages![0]!, id: sixthId, name: 'Bag' },
  ] };
  const entry: Entry = { mode: 'amounts', amounts: [
    { mode: 'packages', packages: [{ packageId: caseId, count: 1 }, { packageId: sleeveId, count: 1 },
      { packageId: fourthId, count: 1 }, { packageId: fifthId, count: 1 }, { packageId: sixthId, count: 1 }], partialAmount: '1', partialUnit: 'each' },
    { mode: 'total', amount: '1', unit: 'kg' },
  ] };
  const rows = initialAmountDrafts(entry, expanded);
  assert.equal(rows?.length, 7);
  assert.equal(amountSetsFromDrafts(rows!, expanded), null);
  assert.equal(entryTotal(amountsEntry(rows!, expanded), expanded), entryTotal(entry, expanded));
});
