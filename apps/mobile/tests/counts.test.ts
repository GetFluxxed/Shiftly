import assert from 'node:assert/strict';
import test from 'node:test';
import { entryKgTotal, entryTotal, entryLabel, weightedQuantityLabel } from '../src/inventory/counts/measurements';
import { countsApi, parseCountLine, stockResetUncertainMessage } from '../src/inventory/counts/api';
import { MutationIdentity, type Request } from '../src/inventory/api';
const product = { productId: '11111111-1111-4111-8111-111111111111', name: 'White Quella', sku: '000184', baseUnit: 'kg' as const, containerAmount: '6' };
const count = { id: product.productId, storeId: 1, businessDate: '2026-09-25', state: 'draft', version: 1,
  startedAt: '2026-09-25T01:00:00Z', startedBy: 'owner', reviewedAt: null, reviewedBy: null, postedAt: null, postedBy: null, totalLines: 1, countedLines: 0, totalProducts: 1, countedProducts: 0 };
function request(value: unknown): Request { return async <T>() => value as T; }

test('full containers and gram partials produce exact kilograms', () => {
  assert.equal(entryTotal({ mode: 'containers', fullContainers: 2, partialAmount: '1250', partialUnit: 'g' }, product), '13.25');
  assert.equal(entryTotal({ mode: 'total', amount: '0.000001', unit: 'g' }, product), '0.000000001');
  assert.equal(entryTotal({ mode: 'total', amount: '0', unit: 'kg' }, product), '0');
  assert.equal(entryTotal({ mode: 'containers', fullContainers: 2, partialAmount: '500', partialUnit: 'g' }, { ...product, containerAmount:'22.6796185' }), '45.859237');
});
test('invalid, incomplete and incompatible measurements do not become zero', () => {
  for (const amount of ['', '-1', 'NaN', '1e2', '.5']) assert.equal(entryTotal({ mode: 'total', amount, unit: 'kg' }, product), null);
  assert.equal(entryTotal({ mode: 'total', amount: '1', unit: 'each' }, product), null);
  assert.equal(entryTotal({ mode: 'containers', fullContainers: NaN, partialAmount: '0', partialUnit: 'g' }, product), null);
  assert.equal(entryTotal({ mode: 'containers', fullContainers: 1, partialAmount: '0', partialUnit: 'g' }, { ...product, containerAmount: null }), null);
});
test('individual items require whole quantities', () => {
  const item = { ...product, baseUnit: 'each' as const, containerAmount: '12' };
  assert.equal(entryTotal({ mode: 'total', amount: '1.5', unit: 'each' }, item), null);
  assert.equal(entryTotal({ mode: 'containers', fullContainers: 2, partialAmount: '3', partialUnit: 'each' }, item), '27');
});
test('weighted items convert mass and fractional equivalents exactly', () => {
  const item = { ...product, baseUnit: 'each' as const, containerAmount: '12', weightPerEachKg: '0.1' };
  assert.equal(entryTotal({ mode: 'total', amount: '4.5', unit: 'each' }, item), '4.5');
  assert.equal(entryKgTotal({ mode: 'total', amount: '4.5', unit: 'each' }, item), '0.45');
  assert.equal(entryTotal({ mode: 'total', amount: '0.45', unit: 'kg' }, item), '4.5');
  assert.equal(entryKgTotal({ mode: 'total', amount: '450', unit: 'g' }, item), '0.45');
  assert.equal(entryTotal({ mode: 'total', amount: '4.123456789', unit: 'each' }, item), '4.123456789');
  assert.equal(entryKgTotal({ mode: 'total', amount: '0.0000005', unit: 'g' }, item), '0.000000001');
  assert.equal(entryTotal({ mode: 'total', amount: '0.0000006', unit: 'g' }, item), '0.00000001');
  assert.equal(entryKgTotal({ mode: 'total', amount: '0.0000004', unit: 'g' }, item), null);
  assert.equal(entryTotal({ mode: 'total', amount: '1.1234567', unit: 'kg' }, product), null);
  assert.equal(weightedQuantityLabel('4.5', '0.45', item), '0.45 kg');
});
test('weighted package partials retain entered mass and reject rounded nonzero zero', () => {
  const option={ id:'22222222-2222-4222-8222-222222222222', productId:product.productId, name:'Tray', amount:'10', kind:'container' as const, active:true, version:1,isDefault:false,containedPackageId:null,containedCount:null,barcodes:[] };
  const item = { ...product, baseUnit: 'each' as const, containerAmount: '12', weightPerEachKg: '0.1', packages:[option] };
  const entry = { mode:'packages' as const, packages:[{ packageId:option.id, count:2 }], partialAmount:'250', partialUnit:'g' as const };
  assert.equal(entryTotal(entry, item), '22.5');
  assert.equal(entryKgTotal(entry, item), '2.25');
  assert.equal(entryTotal({ mode:'total', amount:'0.000000001', unit:'g' }, { ...item, weightPerEachKg:'999999999' }), null);
});
test('historical entry description uses the captured container reference', () => {
  assert.equal(entryLabel({ mode: 'containers', fullContainers: 2, partialAmount: '1250', partialUnit: 'g' }, product), '2 full × 6 kg + 1250 g net partial');
});

test('mixed package counts add exact snapshotted package amounts and loose weight', () => {
  const packages = [{ id:'22222222-2222-4222-8222-222222222222', productId:product.productId, name:'1 kg tub', amount:'1', kind:'container' as const, active:true, version:1, isDefault:false, containedPackageId:null, containedCount:null, barcodes:[] },
    { id:'33333333-3333-4333-8333-333333333333', productId:product.productId, name:'Case of 10', amount:'10', kind:'case' as const, active:true, version:1, isDefault:false, containedPackageId:'22222222-2222-4222-8222-222222222222', containedCount:10, barcodes:[] }];
  const snapshot={...product,packages};
  const entry={mode:'packages' as const,packages:[{packageId:packages[1]!.id,count:2},{packageId:packages[0]!.id,count:3}],partialAmount:'250',partialUnit:'g' as const};
  assert.equal(entryTotal(entry,snapshot),'23.25');
  assert.equal(entryLabel(entry,snapshot),'2 × Case of 10 [10 kg] + 3 × 1 kg tub [1 kg] + 250 g loose');
});

test('package history retains the original pounds label and canonical size', () => {
  const option={id:'22222222-2222-4222-8222-222222222222',productId:product.productId,name:'Bag',amount:'22.6796185',labelAmount:'50',labelUnit:'lb' as const,kind:'container' as const,active:true,version:1,isDefault:false,containedPackageId:null,containedCount:null,barcodes:[]};
  const snapshot={...product,packages:[option]};
  const entry={mode:'packages' as const,packages:[{packageId:option.id,count:2}],partialAmount:'500',partialUnit:'g' as const};
  assert.equal(entryTotal(entry,snapshot),'45.859237');
  assert.equal(entryLabel(entry,snapshot),'2 × Bag [50 lbs = 22.6796185 kg] + 500 g loose');
});

test('mixed package counts reject duplicate, archived, fractional counts, and inexact conversion', () => {
  const option={ id:'22222222-2222-4222-8222-222222222222', productId:product.productId, name:'Tub', amount:'1', kind:'container' as const, active:true, version:1, isDefault:false, containedPackageId:null, containedCount:null, barcodes:[] };
  const snapshot={...product,packages:[option]};
  assert.equal(entryTotal({mode:'packages',packages:[{packageId:option.id,count:1},{packageId:option.id,count:1}],partialAmount:'0',partialUnit:'kg'},snapshot),null);
  assert.equal(entryTotal({mode:'packages',packages:[{packageId:option.id,count:1.5}],partialAmount:'0',partialUnit:'kg'},snapshot),null);
  assert.equal(entryTotal({mode:'packages',packages:[{packageId:option.id,count:1}],partialAmount:'0.000000001',partialUnit:'g'},snapshot),null);
  assert.equal(entryTotal({mode:'packages',packages:[{packageId:option.id,count:1}],partialAmount:'0',partialUnit:'kg'},{...snapshot,packages:[{...option,active:false}]}),null);
});
test('count requests reuse an identity after an uncertain response', async () => {
  const calls: { path: string; body: unknown }[] = []; let failed = false;
  const api = countsApi(async <T>(path: string, options?: Parameters<Request>[1]) => {
    calls.push({ path, body: options?.body });
    if (!failed) { failed = true; throw new Error('Response lost'); }
    return count as T;
  });
  const identity = new MutationIdentity();
  await assert.rejects(api.start('2026-09-25', identity));
  await api.start('2026-09-25', identity);
  assert.deepEqual(calls[0], calls[1]);
  assert.equal((calls[0]?.body as { workflow?: string }).workflow, 'single');
});
test('shelf assignment carries both reviewed versions and store scope', async () => {
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  const line = { ...product, id: '22222222-2222-4222-8222-222222222222', shelfId: null, shelfName: 'Unassigned', quantity: null, entry: null, version: 3, observedAt: null, observedBy: null, area: 'back' as const };
  const shelfId = '33333333-3333-4333-8333-333333333333';
  const api = countsApi(async <T>(path: string, options?: Parameters<Request>[1]) => { calls.push({ path, body: options?.body as Record<string, unknown> }); return { line: { ...line, shelfId, shelfName: 'Walk-in', version: 4 }, count: { ...count, version: 2 } } as T; });
  await api.assignShelf(count as never, line, shelfId, new MutationIdentity());
  assert.equal(calls[0]?.path, `/inventory/counts/${count.id}/lines/${line.id}/assign-shelf`);
  const body = calls[0]!.body;
  assert.deepEqual({ version: body.version, countVersion: body.countVersion, shelfId: body.shelfId, expectedStoreId: body.expectedStoreId }, { version: 3, countVersion: 1, shelfId, expectedStoreId: 1 });
});
test('legacy count payloads default to single pass while malformed two-pass summaries fail closed', async () => {
  const legacyPayload = { ...count };
  const legacy = await countsApi(request(legacyPayload)).detail(product.productId);
  assert.equal(legacy.workflow, 'single');
  assert.equal(legacy.frontTotalLines, 0);
  const { workflow: _workflow, backTotalLines: _backTotal, backCountedLines: _backCounted,
    frontTotalLines: _frontTotal, frontCountedLines: _frontCounted, ...unextended } = legacy;
  await assert.rejects(countsApi(request({ ...unextended, workflow: 'back_front' })).detail(product.productId));
  const twoPass = await countsApi(request({ ...count, workflow: 'back_front', totalLines: 2,
    backTotalLines: 1, backCountedLines: 0, frontTotalLines: 1, frontCountedLines: 0 })).detail(product.productId);
  assert.equal(twoPass.workflow, 'back_front');
  await assert.rejects(countsApi(request({ ...twoPass, frontTotalLines: 2 })).detail(product.productId));
  await assert.rejects(countsApi(request({ ...twoPass, countedLines: 1, backCountedLines: 0, frontCountedLines: 0 })).detail(product.productId));
  await assert.rejects(countsApi(request({ ...legacy, backTotalLines: 1 })).detail(product.productId));
});
test('front count lines require the aggregate Front location', () => {
  const base = { ...product, id: '22222222-2222-4222-8222-222222222222', shelfId: null, shelfName: 'Front',
    quantity: null, entry: null, version: 1, observedAt: null, observedBy: null, area: 'front' };
  assert.equal(parseCountLine(base).area, 'front');
  assert.throws(() => parseCountLine({ ...base, shelfName: 'Walk-in' }));
  assert.throws(() => parseCountLine({ ...base, shelfId: '33333333-3333-4333-8333-333333333333' }));
});
test('weighted count snapshots validate weight scope and preserve measured mass', () => {
  const base = { ...product, baseUnit: 'each' as const, weightPerEachKg: '0.1', id: '22222222-2222-4222-8222-222222222222', shelfId: null, shelfName: 'Front',
    quantity: '4.5', quantityKg: '0.45', entry: { mode: 'total', amount: '450', unit: 'g' }, version: 1, observedAt: null, observedBy: null, area: 'front' };
  assert.equal(parseCountLine(base).quantityKg, '0.45');
  assert.equal(parseCountLine({ ...base, quantityKg: '123456789012345678901234.123456789' }).quantityKg, '123456789012345678901234.123456789');
  assert.throws(() => parseCountLine({ ...base, baseUnit: 'kg' }));
  assert.throws(() => parseCountLine({ ...base, weightPerEachKg: '0' }));
  assert.throws(() => parseCountLine({ ...base, quantityKg: 'not-mass' }));
  assert.throws(() => parseCountLine({ ...base, quantityKg: '1234567890123456789012345' }));
});
test('unknown balances remain null and measured zeros remain zero', async () => {
  const base = { ...product, active: true, countId: null, countedOn: null, updatedAt: null };
  const unknown = await countsApi(request({ items: [{ ...base, quantity: null }], nextCursor: null })).stock();
  assert.equal(unknown.items[0]?.quantity, null);
  const zero = await countsApi(request({ items: [{ ...base, quantity: '0' }], nextCursor: null })).stock();
  assert.equal(zero.items[0]?.quantity, '0');
});
test('malformed count and stock responses fail closed', async () => {
  await assert.rejects(countsApi(request({ ...count, countedLines: 2 })).detail(product.productId));
  await assert.rejects(countsApi(request({ ...count, countedProducts: 2 })).detail(product.productId));
  await assert.rejects(countsApi(request({ items: [{ ...product, quantity: '-1' }], nextCursor: null })).stock());
  await assert.rejects(countsApi(request(count)).detail('../../accounts'));
});
test('signed differences and opening balances survive response parsing', async () => {
  const result = await countsApi(request({ items: [{ ...product, previousQuantity: '18', quantity: '13.25', difference: '-4.75', locations: 2, missing: 0 }], nextCursor: null })).comparison(product.productId);
  assert.equal(result.items[0]?.difference, '-4.75');
});
test('stock reset preview and result responses are verified', async () => {
  const fingerprint = 'a'.repeat(64); const resetId = '22222222-2222-4222-8222-222222222222';
  const preview = await countsApi(request({ storeId: 4, stockFingerprint: fingerprint, productCount: 3, nonzeroProducts: 2, openCountId: null })).resetPreview();
  assert.equal(preview.productCount, 3);
  const result = await countsApi(request({ storeId: 4, resetId, resetProducts: 3, changedProducts: 2 })).resetStock(preview, new MutationIdentity());
  assert.equal(result.changedProducts, 2);
  await assert.rejects(countsApi(request({ ...preview, stockFingerprint: 'A'.repeat(64) })).resetPreview());
  await assert.rejects(countsApi(request({ storeId: 4, resetId, resetProducts: 1, changedProducts: 2 })).resetStock(preview, new MutationIdentity()));
  await assert.rejects(countsApi(request({ storeId: 5, resetId, resetProducts: 3, changedProducts: 2 })).resetStock(preview, new MutationIdentity()));
});
test('stock reset retries preserve request identity and use reset recovery guidance', async () => {
  const calls: { path: string; options: Parameters<Request>[1] }[] = []; let failed = false;
  const preview = { storeId: 4, stockFingerprint: 'b'.repeat(64), productCount: 1, nonzeroProducts: 1, openCountId: null };
  const api = countsApi(async <T>(path: string, options?: Parameters<Request>[1]) => {
    calls.push({ path, options }); if (!failed) { failed = true; throw new Error('Response lost'); }
    return { storeId: 4, resetId: '22222222-2222-4222-8222-222222222222', resetProducts: 1, changedProducts: 1 } as T;
  });
  const identity = new MutationIdentity();
  await assert.rejects(api.resetStock(preview, identity)); await api.resetStock(preview, identity);
  assert.deepEqual(calls[0]?.options?.body, calls[1]?.options?.body);
  assert.equal(calls[0]?.options?.uncertainMessage, stockResetUncertainMessage);
});
test('reset is an accepted stock movement while unknown balances stay unknown', async () => {
  const base = { ...product, active: true, countId: null, countedOn: null, updatedAt: null, quantity: '0', lastMovement: 'reset' };
  const result = await countsApi(request({ items: [base], nextCursor: null })).stock();
  assert.equal(result.items[0]?.lastMovement, 'reset');
});
