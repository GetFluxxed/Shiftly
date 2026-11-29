import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiError } from '../src/api/client';
import { countsApi, type Count, type CountLine, type Entry } from '../src/inventory/counts/api';
import { OfflineCountController } from '../src/inventory/counts/offline/controller';
import { createOfflineCountStorage } from '../src/inventory/counts/offline/storage';
import type { CountOwner, OfflineCountStorage } from '../src/inventory/counts/offline/types';
import type { SecureKeyValue } from '../src/restoration/storage';

const countId = '11111111-1111-4111-8111-111111111111';
const lineId = '22222222-2222-4222-8222-222222222222';
const requestId = '33333333-3333-4333-8333-333333333333';
const owner: CountOwner = { userId: 1, businessId: 2, storeId: 7 };
const count: Count = { id: countId, storeId: 7, businessDate: '2026-10-22', state: 'draft', version: 1,
  startedAt: '2026-10-22T10:00:00Z', startedBy: 'owner', reviewedAt: null, reviewedBy: null, postedAt: null, postedBy: null,
  totalLines: 1, countedLines: 0, totalProducts: 1, countedProducts: 0, workflow: 'single', backTotalLines: 0, backCountedLines: 0, frontTotalLines: 0, frontCountedLines: 0 };
const line: CountLine = { id: lineId, productId: '44444444-4444-4444-8444-444444444444', shelfId: null, shelfName: 'Back',
  name: 'Flour', sku: '001', baseUnit: 'kg', containerAmount: '5', quantity: null, entry: null, version: 1, observedAt: null, observedBy: null, area: 'single' };
const entry: Entry = { mode: 'total', amount: '2', unit: 'kg' };

function memoryKv(): SecureKeyValue & { values: Map<string, string> } {
  const values = new Map<string, string>();
  return { values, get: async key => values.get(key) ?? null, set: async (key, value) => { values.set(key, value); }, remove: async key => { values.delete(key); } };
}
function runtime(api = countsApi(async () => { throw new Error('unexpected request'); })) {
  let status = 'ready'; let activeOwner: CountOwner | null = owner;
  return { value: { context: () => ({ status, owner: activeOwner }), api, revalidate: async () => {}, authorizeOffline: async () => {} },
    online: () => { status = 'ready'; }, offline: () => { status = 'offline'; }, owner: (value: CountOwner | null) => { activeOwner = value; } };
}
async function prepared(storage: OfflineCountStorage) { await storage.prepare(owner, count, [line], 100); }

test('a local save is not reported when its durable line write fails', async () => {
  const base = createOfflineCountStorage(memoryKv(), 'test'); await prepared(base);
  const failing: OfflineCountStorage = { ...base, writeLine: async () => { throw new Error('disk full'); } };
  const env = runtime(), controller = new OfflineCountController(failing, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.open(countId);
  await assert.rejects(controller.save(line, entry), /disk full/);
  assert.equal(controller.getSnapshot().lines[0]?.entry, null);
  assert.deepEqual(controller.getSnapshot().pendingLineIds, []);
});

test('pending entries survive a cold controller restore', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  const env = runtime();
  const first = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  first.activate(owner); await first.open(countId); await first.save(line, entry);
  const second = new OfflineCountController(storage, env.value);
  second.activate(owner); await second.open(countId);
  assert.equal(second.getSnapshot().lines[0]?.quantity, '2');
  assert.deepEqual(second.getSnapshot().pendingLineIds, [lineId]);
});

test('a pending cached draft renews its offline authorization after restore', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  const firstEnv = runtime(), first = new OfflineCountController(storage, firstEnv.value);
  first.activate(owner); await first.open(countId); await first.save(line, entry);
  let authorizations = 0;
  const nextEnv = runtime();
  const restored = new OfflineCountController(storage, { ...nextEnv.value, authorizeOffline: async id => {
    assert.equal(id, countId); authorizations += 1;
  } });
  restored.activate(owner); await restored.restore();
  assert.equal(authorizations, 1);
  assert.deepEqual(restored.getSnapshot().pendingLineIds, [lineId]);
});

test('an authorized offline context can save locally without a network-ready status', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  const env = runtime(), controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.open(countId); env.offline();
  await controller.save(line, entry);
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '2');
});

test('simultaneous saves serialize revisions and the latest value survives a cold restore', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  const env = runtime(), controller = new OfflineCountController(storage, env.value, (() => { let time = 200; return () => time++; })());
  controller.activate(owner); await controller.open(countId); env.offline();
  await Promise.all([controller.save(line, entry), controller.save(line, { mode: 'total', amount: '3', unit: 'kg' })]);
  const restored = new OfflineCountController(storage, env.value); restored.activate(owner); await restored.restore();
  assert.equal(restored.getSnapshot().lines[0]?.quantity, '3');
});

test('restore finds the active prepared count and another count cannot displace pending work', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  const env = runtime();
  const first = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  first.activate(owner); await first.open(countId); await first.save(line, entry);
  const restored = new OfflineCountController(storage, env.value);
  restored.activate(owner); await restored.restore();
  assert.equal(restored.getSnapshot().count?.id, countId);
  await assert.rejects(restored.open('66666666-6666-4666-8666-666666666666'), /Sync or resolve/);
  assert.equal(restored.getSnapshot().count?.id, countId);
  assert.deepEqual(restored.getSnapshot().pendingLineIds, [lineId]);
});

test('a direct open deterministically wins when restore is still loading', async () => {
  const base = createOfflineCountStorage(memoryKv(), 'test'); await prepared(base);
  let release!: () => void, began!: () => void; const gate = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { began = resolve; }); let first = true;
  const delayed: OfflineCountStorage = { ...base, loadActive: async activeOwner => {
    if (first) { first = false; began(); await gate; }
    return base.loadActive(activeOwner);
  } };
  const env = runtime(), controller = new OfflineCountController(delayed, env.value);
  controller.activate(owner); const restoring = controller.restore(); await started;
  const opening = controller.open(countId); release(); await Promise.all([restoring, opening]);
  assert.equal(controller.getSnapshot().status, 'ready');
  assert.equal(controller.getSnapshot().count?.id, countId);
});

test('a scope change clears an old same-id open flight', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  let release!: () => void, began!: () => void; const gate = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { began = resolve; }); let details = 0;
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => {
    details += 1; if (details === 1) { began(); await gate; } return count;
  }, lines: async () => ({ items: [line], nextCursor: null }) };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); const oldOpen = controller.open(countId); await started;
  const nextOwner = { ...owner, userId: 9, businessId: 10 }; controller.activate(nextOwner); env.owner(nextOwner);
  const newOpen = controller.open(countId); await newOpen; release(); await oldOpen;
  assert.equal(controller.getSnapshot().status, 'ready');
  assert.equal(controller.getSnapshot().count?.id, countId);
  assert.ok(details >= 3);
});

test('a scope change clears an old sync flight so the new queue can drain', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test');
  const nextOwner = { ...owner, userId: 9, businessId: 10 };
  for (const itemOwner of [owner, nextOwner]) {
    await storage.prepare(itemOwner, count, [line], 100);
    const stored = (await storage.loadActive(itemOwner))!;
    await storage.writeLine(itemOwner, countId, stored.storageGeneration, { ...stored.lines[0]!,
      desired: { entry, localRevision: 1, updatedAt: 200 } });
  }
  let release!: () => void, began!: () => void; const gate = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { began = resolve; }); let saves = 0;
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count,
    savePersisted: async () => { saves += 1; if (saves === 1) { began(); await gate; } return {
      line: { ...line, entry, quantity: '2', version: 2 }, count: { ...count, countedLines: 1, countedProducts: 1 } }; } };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.restore(); const oldSync = controller.sync(); await started;
  controller.activate(nextOwner); env.owner(nextOwner); await controller.restore(); await controller.sync();
  assert.equal(saves, 2); assert.deepEqual(controller.getSnapshot().pendingLineIds, []);
  release(); await oldSync;
  assert.equal(controller.getSnapshot().count?.id, countId);
});

test('an interrupted replacement leaves the previously committed generation readable', async () => {
  const kv = memoryKv(), storage = createOfflineCountStorage(kv, 'test'); await prepared(storage);
  let fail = true;
  const interrupted = createOfflineCountStorage({ ...kv, set: async (key, value) => {
    if (fail && key.includes('.line.') && key.endsWith('.manifest')) { fail = false; throw new Error('interrupted'); }
    kv.values.set(key, value);
  } }, 'test');
  await assert.rejects(interrupted.prepare(owner, count, [{ ...line, shelfName: 'Changed' }], 300), /interrupted/);
  const restored = await storage.loadActive(owner);
  assert.equal(restored?.lines[0]?.canonical.shelfName, 'Back');
  assert.equal(restored?.preparedAt, 100);
});

test('an unchanged online count renews access without rewriting line generations', async () => {
  const kv = memoryKv(); let lineWrites = 0;
  const storage = createOfflineCountStorage({ ...kv, set: async (key, value) => {
    if (key.includes('.line.')) lineWrites += 1;
    kv.values.set(key, value);
  } }, 'test');
  await prepared(storage); lineWrites = 0;
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.open(countId);
  assert.equal(lineWrites, 0);
  assert.equal(controller.getSnapshot().count?.id, countId);
});

test('an uncertain response replays the identical persisted request', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  const calls: unknown[][] = []; let fail = true;
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, savePersisted: async (...args: Parameters<ReturnType<typeof countsApi>['savePersisted']>) => {
    calls.push(args); if (fail) { fail = false; throw new ApiError('response lost'); }
    return { line: { ...line, entry, quantity: '2', version: 2 }, count: { ...count, countedLines: 1, countedProducts: 1 } };
  } };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry); env.online();
  await controller.sync(); await controller.sync();
  assert.equal(calls.length, 2);
  assert.deepEqual(calls[0], calls[1]);
  assert.deepEqual(controller.getSnapshot().pendingLineIds, []);
});

test('a newer edit made during upload remains queued for the next version', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  let release!: () => void, began!: () => void; const gate = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { began = resolve; });
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, savePersisted: async () => {
    began(); await gate; return { line: { ...line, entry, quantity: '2', version: 2 }, count: { ...count, countedLines: 1, countedProducts: 1 } };
  } };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry); env.online();
  const syncing = controller.sync();
  await started;
  await controller.save(line, { mode: 'total', amount: '3', unit: 'kg' });
  release(); await syncing;
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '3');
  assert.deepEqual(controller.getSnapshot().pendingLineIds, [lineId]);
});

test('a save queued during attempt persistence remains the durable latest intent', async () => {
  const base = createOfflineCountStorage(memoryKv(), 'test'); await prepared(base);
  let release!: () => void, began!: () => void; const gate = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { began = resolve; }); let delayed = false;
  const storage: OfflineCountStorage = { ...base, writeLine: async (...args) => {
    const record = args[3];
    if (!delayed && record.attempt && record.canonical.version === 1) { delayed = true; began(); await gate; }
    return base.writeLine(...args);
  } };
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, savePersisted: async () => ({
    line: { ...line, entry, quantity: '2', version: 2 }, count: { ...count, countedLines: 1, countedProducts: 1 } }) };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry);
  const syncing = controller.sync(); await started;
  const saving = controller.save(line, { mode: 'total', amount: '3', unit: 'kg' }); release();
  await Promise.all([syncing, saving]); env.offline();
  const restored = new OfflineCountController(base, env.value); restored.activate(owner); await restored.restore();
  assert.equal(restored.getSnapshot().lines[0]?.quantity, '3');
  assert.deepEqual(restored.getSnapshot().pendingLineIds, [lineId]);
});

test('a save queued during acknowledgement persistence survives the ack', async () => {
  const base = createOfflineCountStorage(memoryKv(), 'test'); await prepared(base);
  let release!: () => void, began!: () => void; const gate = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { began = resolve; }); let delayed = false;
  const storage: OfflineCountStorage = { ...base, writeLine: async (...args) => {
    const record = args[3];
    if (!delayed && !record.attempt && record.canonical.version === 2) { delayed = true; began(); await gate; }
    return base.writeLine(...args);
  } };
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, savePersisted: async () => ({
    line: { ...line, entry, quantity: '2', version: 2 }, count: { ...count, countedLines: 1, countedProducts: 1 } }) };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry);
  const syncing = controller.sync(); await started;
  const saving = controller.save(line, { mode: 'total', amount: '3', unit: 'kg' }); release();
  await Promise.all([syncing, saving]); env.offline();
  const restored = new OfflineCountController(base, env.value); restored.activate(owner); await restored.restore();
  assert.equal(restored.getSnapshot().lines[0]?.quantity, '3');
  assert.deepEqual(restored.getSnapshot().pendingLineIds, [lineId]);
});

test('a stale record becomes an explicit conflict and preserves the entry', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, savePersisted: async () => { throw new ApiError('Another counter saved this line.', 409, 'stale_record'); } };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry); env.online(); await controller.sync();
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '2');
  assert.equal(controller.getSnapshot().conflicts[lineId], 'Another counter saved this line.');
});

test('conflict resolution cannot discard an edit made during its remote read', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  let release!: () => void, began!: () => void; const gate = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { began = resolve; });
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count,
    line: async () => { began(); await gate; return { ...line, entry, quantity: '2', version: 2 }; } };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry);
  const resolving = controller.resolve(lineId, 'server'); await started;
  await controller.save(line, { mode: 'total', amount: '3', unit: 'kg' }); release();
  await assert.rejects(resolving, /local entry changed/);
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '3');
});

test('keeping a conflicted package count preserves its old numeric total after reference changes', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'reference-conflict'); await prepared(storage);
  const desired: Entry = { mode: 'containers', fullContainers: 2, partialAmount: '0', partialUnit: 'kg' };
  const remote = { ...line, containerAmount: '1.5', version: 2 };
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, line: async () => remote };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 200);
  controller.activate(owner); await controller.open(countId); await controller.save(line, desired);
  await controller.resolve(lineId, 'local');
  const kept = controller.getSnapshot().lines[0]!;
  assert.equal(kept.entry?.mode, 'total');
  assert.equal(kept.entry?.mode === 'total' ? kept.entry.amount : null, '10');
  assert.equal(kept.quantity, '10');
  assert.notEqual(kept.quantity, '3');
});

test('a frozen editor cannot silently recalculate against refreshed measurement references', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'frozen-editor');
  const original = { ...line, containerAmount: '1' };
  await storage.prepare(owner, count, [original], 100);
  const env = runtime(); env.offline();
  const controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.restore();
  const stored = await storage.load(owner, countId); assert.ok(stored);
  const refreshed = { ...original, containerAmount: '1.5', version: 2 };
  await storage.writeLine(owner, countId, stored!.storageGeneration, { canonical: refreshed, desired: null, attempt: null, conflict: null });
  const next = new OfflineCountController(storage, env.value); next.activate(owner); await next.restore();
  await assert.rejects(next.save(original, { mode: 'containers', fullContainers: 2, partialAmount: '0', partialUnit: 'kg' }), /measurement details changed/i);
  assert.equal(next.getSnapshot().lines[0]?.quantity, null);
});

test('weighted item entries retain original mass and fractional equivalents through offline restore', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'weighted-restore');
  const weighted: CountLine = { ...line, baseUnit: 'each', containerAmount: '12', weightPerEachKg: '0.3',
    quantity: '2', quantityKg: '0.6', entry: { mode: 'total', amount: '2', unit: 'each' } };
  await storage.prepare(owner, count, [weighted], 100);
  const env = runtime(); env.offline();
  const first = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  first.activate(owner); await first.restore();
  const measured: Entry = { mode: 'total', amount: '1', unit: 'kg' };
  await first.save(weighted, measured);
  assert.equal(first.getSnapshot().lines[0]?.quantity, '3.333333333');
  assert.equal(first.getSnapshot().lines[0]?.quantityKg, '1');
  const restored = new OfflineCountController(storage, env.value);
  restored.activate(owner); await restored.restore();
  assert.equal(restored.getSnapshot().lines[0]?.weightPerEachKg, '0.3');
  assert.equal(restored.getSnapshot().lines[0]?.quantityKg, '1');
  assert.deepEqual(restored.getSnapshot().lines[0]?.entry, measured);
  assert.deepEqual(restored.getSnapshot().pendingLineIds, [lineId]);
});

test('a frozen weight reference cannot silently recalculate an item count', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'weighted-stale');
  const original: CountLine = { ...line, baseUnit: 'each', weightPerEachKg: '0.1' };
  await storage.prepare(owner, count, [{ ...original, weightPerEachKg: '0.2', version: 2 }], 100);
  const env = runtime(); env.offline();
  const controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.restore();
  await assert.rejects(controller.save(original, { mode: 'total', amount: '0.45', unit: 'kg' }), /measurement details changed/i);
  assert.equal(controller.getSnapshot().lines[0]?.quantity, null);
});

test('nine additive amounts keep their order and authoritative mass after offline restart', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'additive-restore');
  const original: CountLine = { ...line, baseUnit: 'each', containerAmount: '12', weightPerEachKg: '0.3' };
  await storage.prepare(owner, count, [original], 100);
  const env = runtime(); env.offline();
  const first = new OfflineCountController(storage, env.value);
  first.activate(owner); await first.restore();
  const measured: Entry = { mode: 'amounts', amounts: [
    { mode: 'containers', fullContainers: 1, partialAmount: '0', partialUnit: 'each' },
    { mode: 'total', amount: '1', unit: 'kg' },
    { mode: 'total', amount: '0.5', unit: 'each' },
    { mode: 'total', amount: '0', unit: 'each' },
    { mode: 'total', amount: '0', unit: 'each' },
    { mode: 'total', amount: '0', unit: 'each' },
    { mode: 'total', amount: '0', unit: 'each' },
    { mode: 'total', amount: '0', unit: 'each' },
    { mode: 'total', amount: '0', unit: 'each' },
  ] };
  await first.save(original, measured);
  const restored = new OfflineCountController(storage, env.value);
  restored.activate(owner); await restored.restore();
  assert.deepEqual(restored.getSnapshot().lines[0]?.entry, measured);
  assert.equal(restored.getSnapshot().lines[0]?.quantity, '15.833333333');
  assert.equal(restored.getSnapshot().lines[0]?.quantityKg, '4.75');
  assert.equal(restored.getSnapshot().count?.countedProducts, 1);
  assert.deepEqual(restored.getSnapshot().pendingLineIds, [lineId]);
});

test('keeping additive amounts after a size conflict preserves each quantity and entered weight', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'additive-conflict');
  const original: CountLine = { ...line, baseUnit: 'each', containerAmount: '12', weightPerEachKg: '0.1' };
  const remote = { ...original, containerAmount: '24', version: 2 };
  await storage.prepare(owner, count, [original], 100);
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, line: async () => remote };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.restore();
  await controller.save(original, { mode: 'amounts', amounts: [
    { mode: 'containers', fullContainers: 1, partialAmount: '0', partialUnit: 'each' },
    { mode: 'total', amount: '0.45', unit: 'kg' },
  ] });
  await controller.resolve(lineId, 'local');
  assert.deepEqual(controller.getSnapshot().lines[0]?.entry, { mode: 'amounts', amounts: [
    { mode: 'total', amount: '12', unit: 'each' },
    { mode: 'total', amount: '0.45', unit: 'kg' },
  ] });
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '16.5');
  assert.equal(controller.getSnapshot().lines[0]?.quantityKg, '1.65');
});

test('keeping a weighed total conflict preserves submitted mass against the chosen reference', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'weighted-conflict');
  const original: CountLine = { ...line, baseUnit: 'each', weightPerEachKg: '0.1' };
  const remote = { ...original, weightPerEachKg: '0.2', version: 2 };
  await storage.prepare(owner, count, [original], 100);
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, line: async () => remote };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.restore();
  const measured: Entry = { mode: 'total', amount: '0.45', unit: 'kg' };
  await controller.save(original, measured);
  await controller.resolve(lineId, 'local');
  assert.deepEqual(controller.getSnapshot().lines[0]?.entry, measured);
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '2.25');
  assert.equal(controller.getSnapshot().lines[0]?.quantityKg, '0.45');
});

test('a mixed package and weighed partial conflict requires review when item weight changes', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'weighted-mixed-conflict');
  const original: CountLine = { ...line, baseUnit: 'each', containerAmount: '12', weightPerEachKg: '0.1' };
  const remote = { ...original, weightPerEachKg: '0.2', version: 2 };
  await storage.prepare(owner, count, [original], 100);
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, line: async () => remote };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.restore();
  const measured: Entry = { mode: 'containers', fullContainers: 1, partialAmount: '0.05', partialUnit: 'kg' };
  await controller.save(original, measured);
  await assert.rejects(controller.resolve(lineId, 'local'), /weight per item changed/i);
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '12.5');
  assert.equal(controller.getSnapshot().lines[0]?.quantityKg, '1.25');
  assert.deepEqual(controller.getSnapshot().pendingLineIds, [lineId]);
});

test('a delayed response cannot expose or mutate another active scope', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  let release!: () => void, began!: () => void; const gate = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { began = resolve; });
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => count, savePersisted: async () => { began(); await gate; return {
    line: { ...line, entry, quantity: '2', version: 2 }, count: { ...count, countedLines: 1, countedProducts: 1 } }; } };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry); env.online();
  const syncing = controller.sync(); await started; controller.activate({ ...owner, storeId: 8 }); env.owner({ ...owner, storeId: 8 }); release(); await syncing;
  assert.equal(controller.getSnapshot().count, null);
  const restored = await storage.load(owner, countId);
  assert.equal(restored?.lines[0]?.attempt?.requestId, requestId);
});

test('online preparation follows every page and rejects an incomplete snapshot', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test');
  let details = 0, pages = 0;
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }),
    detail: async () => { details += 1; return count; },
    lines: async (_id: string, _q = '', after = '') => { pages += 1; return after
      ? { items: [], nextCursor: null } : { items: [], nextCursor: '55555555-5555-4555-8555-555555555555' }; } };
  const env = runtime(api); env.online();
  const controller = new OfflineCountController(storage, env.value);
  controller.activate(owner);
  await assert.rejects(controller.open(countId), /changed while it was being prepared/);
  assert.equal(details, 2); assert.equal(pages, 2);
  assert.equal(await storage.load(owner, countId), null);
});

test('online preparation commits all paginated lines before becoming available offline', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test');
  const second = { ...line, id: '77777777-7777-4777-8777-777777777777', shelfId: '88888888-8888-4888-8888-888888888888', shelfName: 'Front' };
  const complete = { ...count, totalLines: 2 };
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }), detail: async () => complete,
    lines: async (_id: string, _q = '', after = '') => after
      ? { items: [second], nextCursor: null } : { items: [line], nextCursor: '55555555-5555-4555-8555-555555555555' } };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 500);
  controller.activate(owner); await controller.open(countId); controller.activate(null); env.offline();
  const restored = new OfflineCountController(storage, env.value); restored.activate(owner); await restored.restore();
  assert.deepEqual(restored.getSnapshot().lines.map(item => item.id), [lineId, second.id]);
  assert.equal(restored.getSnapshot().preparedAt, 500);
});

test('replaying an acknowledged old operation does not reopen a remotely closed count', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'test'); await prepared(storage);
  let lost = true;
  const closed: Count = { ...count, version: 4, state: 'review', countedLines: 1, countedProducts: 1 };
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }),
    detail: async () => lost ? count : closed,
    savePersisted: async () => {
      if (lost) { lost = false; throw new ApiError('response lost'); }
      return { line: { ...line, entry, quantity: '2', version: 2 },
        count: { ...count, version: 2, countedLines: 1, countedProducts: 1 } };
    },
  };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry);
  await controller.sync(); await controller.sync();
  assert.equal(controller.getSnapshot().count?.state, 'review');
  assert.equal(controller.getSnapshot().count?.version, 4);
  assert.deepEqual(controller.getSnapshot().pendingLineIds, []);
  await assert.rejects(controller.save(line, entry), /not available for editing/);
});

const extraLine: CountLine = { ...line, id: '55555555-5555-4555-8555-555555555555',
  productId: '66666666-6666-4666-8666-666666666666', name: 'Sugar', shelfId: null, shelfName: 'Unassigned' };

function catalogRuntime() {
  let expanded = false, saved = false, failDownload = false;
  let includes = 0, uploads = 0;
  const remoteCount = (): Count => ({ ...count, version: saved && expanded ? 4 : saved ? 3 : expanded ? 2 : 1,
    totalLines: expanded ? 2 : 1, totalProducts: expanded ? 2 : 1,
    countedLines: saved ? 1 : 0, countedProducts: saved ? 1 : 0,
    configurationChanged: !expanded, catalogProductsAvailable: !expanded });
  const savedLine = (): CountLine => saved
    ? { ...line, entry, quantity: '2', version: 2, observedAt: '2026-10-22T11:00:00Z', observedBy: 'owner' } : line;
  const api = { ...countsApi(async () => { throw new Error('unexpected'); }),
    detail: async () => remoteCount(),
    includeCatalog: async (item: Count) => { assert.equal(item.id, countId); includes++; expanded = true; return remoteCount(); },
    savePersisted: async (_id: string, current: CountLine, desired: Entry) => {
      assert.equal(current.id, lineId); assert.equal(current.version, 1); assert.deepEqual(desired, entry);
      uploads++; saved = true; return { line: savedLine(), count: remoteCount() };
    },
    lines: async () => {
      if (failDownload) throw new ApiError('Connection lost');
      return { items: expanded ? [savedLine(), extraLine] : [savedLine()], nextCursor: null };
    },
  };
  const env = runtime(api);
  return { ...env, value: { ...env.value, canIncludeCatalog: () => true },
    failDownload: (value: boolean) => { failDownload = value; }, includes: () => includes, uploads: () => uploads };
}

test('opening a clean old snapshot appends active catalog items without rewriting counted lines', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'catalog'); await prepared(storage);
  const env = catalogRuntime(); const controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.open(countId);
  assert.equal(env.includes(), 1);
  assert.equal(controller.getSnapshot().lines.length, 2);
  assert.equal(controller.getSnapshot().lines[0]?.id, lineId);
  assert.equal(controller.getSnapshot().lines[1]?.entry, null);
  assert.equal(controller.getSnapshot().count?.configurationChanged, false);
});

test('catalog expansion syncs queued entries then prepares new uncounted lines', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'catalog'); await prepared(storage);
  const env = catalogRuntime(); env.offline();
  const controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry);
  env.online(); await controller.sync();
  assert.equal(env.includes(), 1); assert.equal(env.uploads(), 1);
  assert.deepEqual(controller.getSnapshot().pendingLineIds, []);
  assert.equal(controller.getSnapshot().count?.totalProducts, 2);
  assert.equal(controller.getSnapshot().count?.countedProducts, 1);
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '2');
  assert.equal(controller.getSnapshot().lines[1]?.quantity, null);
});

test('lost connection after catalog expansion preserves old entries on cold restore until the new lines download', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'catalog'); await prepared(storage);
  const env = catalogRuntime(); env.offline();
  const controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry);
  env.online(); env.failDownload(true); await controller.sync();
  assert.equal(controller.getSnapshot().count?.totalLines, 2);
  assert.equal(controller.getSnapshot().lines.length, 1);
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '2');
  env.offline();
  const restored = new OfflineCountController(storage, env.value);
  restored.activate(owner); await restored.restore();
  assert.equal(restored.getSnapshot().status, 'ready');
  assert.equal(restored.getSnapshot().count?.totalLines, 2);
  assert.equal(restored.getSnapshot().lines[0]?.quantity, '2');
  env.online(); env.failDownload(false); await restored.sync();
  assert.equal(restored.getSnapshot().lines.length, 2);
  assert.equal(env.uploads(), 1);
  assert.equal(env.includes(), 1);
});

test('view-only count readers never append catalog products', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'catalog'); await prepared(storage);
  const env = catalogRuntime();
  const controller = new OfflineCountController(storage, { ...env.value, canIncludeCatalog: () => false });
  controller.activate(owner); await controller.open(countId);
  assert.equal(env.includes(), 0);
  assert.equal(controller.getSnapshot().lines.length, 1);
});

test('an uncertain catalog append can be recovered without duplicating queued observations', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'catalog'); await prepared(storage);
  const env = catalogRuntime(); env.offline();
  const api = { ...env.value.api, includeCatalog: async (item: Count, id: string) => {
    await env.value.api.includeCatalog(item, id);
    throw new ApiError('Connection lost');
  } };
  const first = new OfflineCountController(storage, { ...env.value, api });
  first.activate(owner); await first.open(countId); await first.save(line, entry);
  env.online(); await first.sync();
  assert.deepEqual(first.getSnapshot().pendingLineIds, []);
  assert.equal(first.getSnapshot().lines[0]?.quantity, '2');
  const restored = new OfflineCountController(storage, env.value);
  restored.activate(owner); await restored.restore(); await restored.sync();
  assert.equal(env.includes(), 1); assert.equal(env.uploads(), 1);
  assert.equal(restored.getSnapshot().lines.length, 2);
  assert.deepEqual(restored.getSnapshot().pendingLineIds, []);
});

test('a new local edit during an expanded-list download survives instead of being replaced', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'catalog'); await prepared(storage);
  const env = catalogRuntime(); env.offline();
  let release!: () => void, started!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  const downloading = new Promise<void>(resolve => { started = resolve; });
  const api = { ...env.value.api, lines: async () => { started(); await gate; return env.value.api.lines(countId); } };
  const controller = new OfflineCountController(storage, { ...env.value, api });
  controller.activate(owner); await controller.open(countId); await controller.save(line, entry);
  env.online(); const sync = controller.sync(); await downloading;
  await controller.save(controller.getSnapshot().lines[0]!, { mode: 'total', amount: '3', unit: 'kg' });
  release(); await sync;
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '3');
  assert.deepEqual(controller.getSnapshot().pendingLineIds, [lineId]);
  env.offline(); const restored = new OfflineCountController(storage, env.value);
  restored.activate(owner); await restored.restore();
  assert.equal(restored.getSnapshot().lines[0]?.quantity, '3');
  assert.deepEqual(restored.getSnapshot().pendingLineIds, [lineId]);
});


test('an uncertain append on a clean count persists a retry marker across offline restore', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'catalog'); await prepared(storage);
  const env = catalogRuntime();
  const api = { ...env.value.api, includeCatalog: async (item: Count, id: string) => {
    await env.value.api.includeCatalog(item, id);
    throw new ApiError('Connection lost');
  } };
  const first = new OfflineCountController(storage, { ...env.value, api });
  first.activate(owner); await first.open(countId);
  assert.equal(first.getSnapshot().count?.catalogProductsAvailable, true);
  env.offline(); const restored = new OfflineCountController(storage, env.value);
  restored.activate(owner); await restored.restore();
  assert.equal(restored.getSnapshot().count?.catalogProductsAvailable, true);
  env.online(); await restored.sync();
  assert.equal(env.includes(), 1);
  assert.equal(restored.getSnapshot().lines.length, 2);
  assert.equal(restored.getSnapshot().count?.catalogProductsAvailable, false);
});

test('two-pass entries remain independent and a blank front is not counted as zero', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'two-pass');
  const back = { ...line, area: 'back' as const, shelfName: 'Back stock' };
  const front: CountLine = { ...line, id: '99999999-9999-4999-8999-999999999999', area: 'front', shelfName: 'Front', shelfId: null };
  const twoPass: Count = { ...count, workflow: 'back_front', totalLines: 2, totalProducts: 1,
    backTotalLines: 1, backCountedLines: 0, frontTotalLines: 1, frontCountedLines: 0 };
  await storage.prepare(owner, twoPass, [back, front], 100);
  const env = runtime(); env.offline();
  const controller = new OfflineCountController(storage, env.value, () => 200);
  controller.activate(owner); await controller.restore();
  assert.equal(controller.getSnapshot().count?.countedProducts, 0);
  assert.equal(controller.getSnapshot().count?.frontCountedLines, 0);
  await controller.save(back, entry);
  assert.equal(controller.getSnapshot().lines.find(item => item.area === 'back')?.quantity, '2');
  assert.equal(controller.getSnapshot().lines.find(item => item.area === 'front')?.quantity, null);
  assert.equal(controller.getSnapshot().count?.backCountedLines, 1);
  assert.equal(controller.getSnapshot().count?.countedProducts, 0);
  await controller.save(front, { mode: 'total', amount: '0.5', unit: 'kg' });
  assert.equal(controller.getSnapshot().lines.find(item => item.area === 'back')?.quantity, '2');
  assert.equal(controller.getSnapshot().lines.find(item => item.area === 'front')?.quantity, '0.5');
  assert.equal(controller.getSnapshot().count?.countedProducts, 1);
});

test('a lost two-pass adoption response reloads the new lines without losing the old back line', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'adoption'); await prepared(storage);
  const front: CountLine = { ...line, id: '99999999-9999-4999-8999-999999999999', area: 'front', shelfName: 'Front' };
  let adopted = false, enableCalls = 0;
  const remote = (): Count => adopted ? { ...count, workflow: 'back_front', version: 2, totalLines: 2,
    backTotalLines: 1, backCountedLines: 0, frontTotalLines: 1, frontCountedLines: 0 } : count;
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }),
    detail: async () => remote(), lines: async () => ({ items: adopted ? [{ ...line, area: 'back' as const }, front] : [line], nextCursor: null }),
    enableTwoPass: async () => { enableCalls += 1; adopted = true; throw new ApiError('Response lost'); } };
  const env = runtime(api);
  const controller = new OfflineCountController(storage, { ...env.value, canEnableTwoPass: () => true });
  controller.activate(owner); await controller.open(countId);
  await assert.rejects(controller.enableTwoPass(), /Response lost/);
  await controller.enableTwoPass();
  assert.equal(enableCalls, 1);
  assert.equal(controller.getSnapshot().count?.workflow, 'back_front');
  assert.deepEqual(controller.getSnapshot().lines.map(item => item.area), ['back', 'front']);
});

test('two-pass adoption locks local saves until the complete replacement is durable', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'adoption-lock'); await prepared(storage);
  const front: CountLine = { ...line, id: '99999999-9999-4999-8999-999999999999', area: 'front', shelfName: 'Front' };
  let adopted = false, release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  const remote = (): Count => adopted ? { ...count, workflow: 'back_front', version: 2, totalLines: 2,
    backTotalLines: 1, backCountedLines: 0, frontTotalLines: 1, frontCountedLines: 0 } : count;
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => { await gate; return remote(); },
    lines: async () => ({ items: [{ ...line, area: 'back' as const }, front], nextCursor: null }),
    enableTwoPass: async () => { adopted = true; return remote(); } };
  const env = runtime(api); env.offline();
  const controller = new OfflineCountController(storage, { ...env.value, canEnableTwoPass: () => true });
  controller.activate(owner); await controller.restore(); env.online();
  const adoption = controller.enableTwoPass();
  assert.equal(controller.getSnapshot().adopting, true);
  await assert.rejects(controller.save(line, entry), /not available for editing/);
  release(); await adoption;
  assert.equal(controller.getSnapshot().adopting, false);
  assert.equal(controller.getSnapshot().lines.length, 2);
  assert.deepEqual(controller.getSnapshot().pendingLineIds, []);
});

test('remote adoption keeps known front progress while an old back-line save is pending', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'remote-adoption'); await prepared(storage);
  const remote: Count = { ...count, workflow: 'back_front', version: 2, totalLines: 2, backTotalLines: 1,
    backCountedLines: 0, frontTotalLines: 1, frontCountedLines: 0 };
  let uploadStarted!: () => void, release!: () => void;
  const started = new Promise<void>(resolve => { uploadStarted = resolve; });
  const gate = new Promise<void>(resolve => { release = resolve; });
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => remote,
    savePersisted: async () => { uploadStarted(); await gate; return {
      line: { ...line, area: 'back' as const, entry, quantity: '2', version: 2 },
      count: { ...remote, countedLines: 1, backCountedLines: 1 },
    }; },
    lines: async () => ({ items: [{ ...line, area: 'back' as const, entry, quantity: '2', version: 2 },
      { ...line, id: '99999999-9999-4999-8999-999999999999', area: 'front' as const, shelfName: 'Front' }], nextCursor: null }) };
  const env = runtime(api); env.offline();
  const controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.restore(); await controller.save(line, entry);
  env.online(); const syncing = controller.sync(); await started;
  assert.equal(controller.getSnapshot().count?.frontTotalLines, 1);
  assert.equal(controller.getSnapshot().count?.frontCountedLines, 0);
  assert.equal(controller.getSnapshot().count?.countedProducts, 0);
  release(); await syncing;
  assert.equal(controller.getSnapshot().lines.length, 2);
});

test('failed sync after remote adoption keeps a queued legacy line visible as back stock after restart', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'remote-adoption-failure'); await prepared(storage);
  const remote: Count = { ...count, workflow: 'back_front', version: 2, totalLines: 2, backTotalLines: 1,
    backCountedLines: 0, frontTotalLines: 1, frontCountedLines: 0 };
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => remote,
    savePersisted: async () => { throw new ApiError('Connection lost'); } };
  const env = runtime(api); env.offline();
  const controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.restore(); await controller.save(line, entry);
  env.online(); await controller.sync();
  assert.equal(controller.getSnapshot().count?.workflow, 'back_front');
  assert.equal(controller.getSnapshot().lines[0]?.area, 'back');
  assert.deepEqual(controller.getSnapshot().pendingLineIds, [lineId]);
  env.offline();
  const restored = new OfflineCountController(storage, env.value);
  restored.activate(owner); await restored.restore();
  assert.equal(restored.getSnapshot().lines[0]?.area, 'back');
  assert.equal(restored.getSnapshot().lines[0]?.quantity, '2');
  assert.deepEqual(restored.getSnapshot().pendingLineIds, [lineId]);
});

test('an old adoption completion cannot clear a new owner adoption lock', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'adoption-scope'); await prepared(storage);
  const otherOwner: CountOwner = { ...owner, userId: 9, storeId: 8 };
  const otherCount: Count = { ...count, id: '77777777-7777-4777-8777-777777777777', storeId: 8 };
  const otherLine: CountLine = { ...line, id: '88888888-8888-4888-8888-888888888888' };
  await storage.prepare(otherOwner, otherCount, [otherLine], 100);
  let detailCall = 0, releaseFirst!: () => void, releaseSecond!: () => void;
  const firstGate = new Promise<void>(resolve => { releaseFirst = resolve; });
  const secondGate = new Promise<void>(resolve => { releaseSecond = resolve; });
  const env = runtime();
  const api = { ...env.value.api, detail: async () => {
    detailCall += 1;
    if (detailCall === 1) await firstGate;
    else if (detailCall === 2) await secondGate;
    const active = env.value.context().owner;
    return active?.storeId === 8 ? otherCount : count;
  } };
  const controller = new OfflineCountController(storage, { ...env.value, api, canEnableTwoPass: () => true });
  env.offline(); controller.activate(owner); await controller.restore(); env.online();
  const first = controller.enableTwoPass();
  controller.activate(otherOwner); env.owner(otherOwner); env.offline(); await controller.restore(); env.online();
  const second = controller.enableTwoPass();
  assert.equal(controller.getSnapshot().adopting, true);
  releaseFirst(); await assert.rejects(first, /active account or store changed/i);
  assert.equal(controller.getSnapshot().adopting, true);
  await assert.rejects(controller.save(otherLine, entry), /not available for editing/);
  releaseSecond(); await assert.rejects(second);
});

test('catalog refresh uploads an old-reference measurement before replacing unobserved references', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'catalog-refresh'); await prepared(storage);
  const desired: Entry = { mode: 'containers', fullContainers: 1, partialAmount: '0', partialUnit: 'kg' };
  let uploaded = false, refreshed = false;
  const changed = (): Count => ({ ...count, version: refreshed ? 4 : uploaded ? 3 : 2, configurationChanged: !refreshed,
    catalogRefreshAvailable: !refreshed });
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => changed(),
    savePersisted: async (_id: string, current: CountLine, saved: Entry) => {
      assert.equal(refreshed, false); assert.equal(current.containerAmount, '5'); assert.deepEqual(saved, desired); uploaded = true;
      return { line: { ...current, entry: saved, quantity: '5', version: 2 }, count: changed() };
    },
    includeCatalog: async () => { assert.equal(uploaded, true); refreshed = true; return changed(); },
    lines: async () => ({ items: [{ ...line, containerAmount: '5', entry: desired, quantity: '5', version: 2 }], nextCursor: null }) };
  const env = runtime(api); env.offline();
  const controller = new OfflineCountController(storage, { ...env.value, canIncludeCatalog: () => true }, () => 200, () => requestId);
  controller.activate(owner); await controller.restore(); await controller.save(line, desired);
  env.online(); await controller.sync();
  assert.equal(uploaded, true); assert.equal(refreshed, true);
  assert.equal(controller.getSnapshot().lines[0]?.quantity, '5');
  assert.equal(controller.getSnapshot().lines[0]?.containerAmount, '5');
  assert.equal(controller.getSnapshot().count?.catalogRefreshAvailable, false);
});

test('cancellation drains pending entries even when later catalog reconciliation fails', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'cancel-refresh'); await prepared(storage);
  let uploaded = false, cancelled = false;
  const changed: Count = { ...count, version: 2, configurationChanged: true, catalogRefreshAvailable: true };
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => changed,
    savePersisted: async (_id: string, current: CountLine, saved: Entry) => { uploaded = true; return {
      line: { ...current, entry: saved, quantity: '2', version: 2 }, count: { ...changed, version: 3 },
    }; }, includeCatalog: async () => { throw new ApiError('Catalog still has incompatible changes'); },
    transition: async (_item: Count, action: string) => { assert.equal(action, 'cancel'); cancelled = true; return { ...changed, version: 4, state: 'cancelled' as const }; } };
  const env = runtime(api); env.offline();
  const controller = new OfflineCountController(storage, { ...env.value, canIncludeCatalog: () => true }, () => 200, () => requestId);
  controller.activate(owner); await controller.restore(); await controller.save(line, entry);
  env.online(); const result = await controller.cancel();
  assert.equal(uploaded, true); assert.equal(cancelled, true); assert.equal(result.state, 'cancelled');
  assert.deepEqual(controller.getSnapshot().pendingLineIds, []);
});

test('a lost cancellation response recovers from fresh cancelled state without another mutation', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'cancel-recovery'); await prepared(storage);
  let cancelled = false, calls = 0;
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }),
    detail: async () => cancelled ? { ...count, version: 2, state: 'cancelled' as const } : count,
    transition: async () => { calls += 1; cancelled = true; throw new ApiError('Response lost'); } };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.open(countId);
  await assert.rejects(controller.cancel(), /Response lost/);
  const recovered = await controller.cancel();
  assert.equal(recovered.state, 'cancelled'); assert.equal(calls, 1);
  assert.equal(controller.getSnapshot().count?.state, 'cancelled');
});

test('lost catalog-refresh response still forces same-size snapshot replacement on retry', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'refresh-recovery'); await prepared(storage);
  let refreshed = false, lose = true, downloads = 0;
  const remote = (): Count => refreshed ? { ...count, version: 2, configurationChanged: false, catalogRefreshAvailable: false }
    : { ...count, configurationChanged: true, catalogRefreshAvailable: true };
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => remote(),
    includeCatalog: async () => { refreshed = true; if (lose) { lose = false; throw new ApiError('Response lost'); } return remote(); },
    lines: async () => { downloads += 1; return { items: [{ ...line, containerAmount: '1.5', version: 2 }], nextCursor: null }; } };
  const env = runtime(api), controller = new OfflineCountController(storage, { ...env.value, canIncludeCatalog: () => true });
  controller.activate(owner); await controller.open(countId);
  await controller.sync();
  assert.equal(controller.getSnapshot().lines[0]?.containerAmount, '1.5');
  assert.ok(downloads >= 1);
});

test('failed same-size refresh download remains required across restart', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'refresh-download'); await prepared(storage);
  let refreshed = false, failDownload = true;
  const remote = (): Count => refreshed ? { ...count, version: 2, configurationChanged: false, catalogRefreshAvailable: false }
    : { ...count, configurationChanged: true, catalogRefreshAvailable: true };
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => remote(),
    includeCatalog: async () => { refreshed = true; return remote(); }, lines: async () => {
      if (failDownload) throw new ApiError('Connection lost');
      return { items: [{ ...line, containerAmount: '1.5', version: 2 }], nextCursor: null };
    } };
  const env = runtime(api), first = new OfflineCountController(storage, { ...env.value, canIncludeCatalog: () => true });
  first.activate(owner); await first.open(countId);
  assert.equal(first.getSnapshot().lines[0]?.containerAmount, '5');
  const restored = new OfflineCountController(storage, { ...env.value, canIncludeCatalog: () => true });
  restored.activate(owner); await restored.restore();
  failDownload = false; await restored.sync();
  assert.equal(restored.getSnapshot().lines[0]?.containerAmount, '1.5');
});

test('open does not take the metadata fast path when prepared lines have an older snapshot version', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'snapshot-fast-path'); await prepared(storage);
  const newer: Count = { ...count, version: 2, configurationChanged: false, catalogRefreshAvailable: false };
  await storage.writeCount(owner, newer);
  let downloads = 0;
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => newer,
    lines: async () => { downloads += 1; return { items: [{ ...line, containerAmount: '1.5', version: 2 }], nextCursor: null }; } };
  const env = runtime(api), controller = new OfflineCountController(storage, env.value);
  controller.activate(owner); await controller.open(countId);
  assert.ok(downloads >= 1);
  assert.equal(controller.getSnapshot().lines[0]?.containerAmount, '1.5');
});

test('a contiguous ordinary save advances the snapshot marker without downloading every line', async () => {
  const storage = createOfflineCountStorage(memoryKv(), 'save-snapshot'); await prepared(storage);
  let saved = false, lineFetches = 0;
  const savedCount: Count = { ...count, version: 2, countedLines: 1, countedProducts: 1 };
  const savedLine: CountLine = { ...line, version: 2, entry, quantity: '2' };
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => saved ? savedCount : count,
    savePersisted: async () => { saved = true; return { count: savedCount, line: savedLine }; },
    lines: async () => { lineFetches += 1; return { items: [savedLine], nextCursor: null }; } };
  const env = runtime(api); env.offline();
  const controller = new OfflineCountController(storage, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.restore(); await controller.save(line, entry);
  env.online(); await controller.sync();
  assert.equal(lineFetches, 0);
  assert.equal((await storage.load(owner, countId))?.snapshotVersion, 2);
});

test('a failed snapshot checkpoint never marks the remaining prepared lines current', async () => {
  const base = createOfflineCountStorage(memoryKv(), 'save-checkpoint'); await prepared(base);
  const failing: OfflineCountStorage = { ...base, advanceSnapshotVersion: async () => { throw new Error('checkpoint failed'); } };
  let saved = false;
  const savedCount: Count = { ...count, version: 2, countedLines: 1, countedProducts: 1 };
  const savedLine: CountLine = { ...line, version: 2, entry, quantity: '2' };
  const api = { ...countsApi(async () => { throw new Error('unexpected request'); }), detail: async () => saved ? savedCount : count,
    savePersisted: async () => { saved = true; return { count: savedCount, line: savedLine }; } };
  const env = runtime(api); env.offline();
  const controller = new OfflineCountController(failing, env.value, () => 200, () => requestId);
  controller.activate(owner); await controller.restore(); await controller.save(line, entry);
  env.online(); await controller.sync();
  const durable = await base.load(owner, countId);
  assert.equal(durable?.count.version, 2);
  assert.equal(durable?.snapshotVersion, 1);
  assert.equal(durable?.lines[0]?.canonical.version, 2);
});
