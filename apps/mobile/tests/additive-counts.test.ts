import assert from 'node:assert/strict';
import test from 'node:test';
import { parseCountLine, type Entry } from '../src/inventory/counts/api';
import { entryAtoms, entryKgTotal, entryLabel, entryTotal } from '../src/inventory/counts/measurements';

const productId = '11111111-1111-4111-8111-111111111111';
const packageId = '22222222-2222-4222-8222-222222222222';
const product = { productId, name: 'Flour', sku: 'F-1', baseUnit: 'kg' as const, containerAmount: '5', packages: [{ id: packageId, productId, name: 'Bag', amount: '2.5', kind: 'container' as const, active: true, version: 1, isDefault: false, containedPackageId: null, containedCount: null, barcodes: [] }] };
const line = { ...product, id: '33333333-3333-4333-8333-333333333333', shelfId: null, shelfName: 'Unassigned', quantity: '9.75', version: 1, observedAt: null, observedBy: null, area: 'single' as const };

test('additive entries sum mixed atoms exactly and preserve label order', () => {
  const entry: Entry = { mode: 'amounts', amounts: [
    { mode: 'containers', fullContainers: 1, partialAmount: '250', partialUnit: 'g' },
    { mode: 'packages', packages: [{ packageId, count: 1 }], partialAmount: '0', partialUnit: 'kg' },
    { mode: 'total', amount: '2', unit: 'kg' },
  ] };
  assert.equal(entryTotal(entry, product), '9.75');
  assert.equal(entryAtoms(entry).length, 3);
  assert.equal(entryLabel(entry, product), '1 full × 5 kg + 250 g net partial + 1 × Bag [2.5 kg] + 0 kg loose + Measured total: 2 kg');
  assert.equal(parseCountLine({ ...line, entry }).entry?.mode, 'amounts');
});

test('weighted additive entries sum authoritative component mass and fractional items', () => {
  const weighted = { ...product, baseUnit: 'each' as const, containerAmount: '10', weightPerEachKg: '0.1', packages: [{ ...product.packages[0]!, amount: '4' }] };
  const entry: Entry = { mode: 'amounts', amounts: [
    { mode: 'total', amount: '1.5', unit: 'each' },
    { mode: 'total', amount: '250', unit: 'g' },
    { mode: 'packages', packages: [{ packageId, count: 1 }], partialAmount: '0.0000006', partialUnit: 'g' },
  ] };
  assert.equal(entryTotal(entry, weighted), '8.00000001');
  assert.equal(entryKgTotal(entry, weighted), '0.800000001');
});

test('additive parsing rejects empty, oversized, and nested wrappers', () => {
  const atom = { mode: 'total', amount: '1', unit: 'kg' } as const;
  for (const entry of [
    { mode: 'amounts', amounts: [] },
    { mode: 'amounts', amounts: Array.from({ length: 10 }, () => atom) },
    { mode: 'amounts', amounts: [{ mode: 'amounts', amounts: [atom] }] },
  ]) { assert.throws(() => parseCountLine({ ...line, quantity: '1', entry })); assert.equal(entryTotal(entry as Entry, product), null); }
});

test('additive totals enforce canonical and kilogram projection bounds', () => {
  const huge = { ...product, baseUnit: 'each' as const, containerAmount: null, weightPerEachKg: '999999999' };
  const valid: Entry = { mode: 'amounts', amounts: [{ mode: 'total', amount: '999999999', unit: 'each' }, { mode: 'total', amount: '0', unit: 'each' }] };
  assert.equal(entryTotal(valid, huge), '999999999');
  assert.equal(entryKgTotal(valid, huge), '999999998000000001');
  const overflow: Entry = { mode: 'amounts', amounts: [{ mode: 'total', amount: '999999999', unit: 'each' }, { mode: 'total', amount: '999999999', unit: 'each' }, { mode: 'total', amount: '999999999', unit: 'each' }] };
  assert.equal(entryKgTotal(overflow, { ...huge, weightPerEachKg: '999999999999999999999999' }), null);
});

test('legacy single atoms remain unchanged', () => {
  const entry: Entry = { mode: 'total', amount: '1.25', unit: 'kg' };
  assert.deepEqual(entryAtoms(entry), [entry]);
  assert.equal(entryTotal(entry, product), '1.25');
});

test('nine flat atoms parse, preserve order, and sum exactly', () => {
  const amounts = Array.from({ length: 9 }, (_, index) => ({ mode: 'total' as const, amount: String(index + 1), unit: 'kg' as const }));
  const entry: Entry = { mode: 'amounts', amounts };
  assert.deepEqual(entryAtoms(entry), amounts);
  assert.equal(entryTotal(entry, product), '45');
  assert.deepEqual(parseCountLine({ ...line, quantity: '45', entry }).entry, entry);
});
