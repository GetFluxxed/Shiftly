import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { allowedChecklistRole, localDate, parseChecklist, editableFields, toggled, prepareMutation, loadChecklist, saveChecklist, prepareCompletion, completeChecklist, parseChecklistReportPage, loadChecklistReports, loadChecklistReport, parseChecklistDay, loadChecklistDay, checklistStatus, groupedChecklistReports, walkthroughKinds, walkthroughLabel, type Walkthrough } from '../src/checklists/api';
import { savedRoute } from '../src/restoration/policy';
import { appTarget, appParent } from '../src/navigation/routes';
import type { Actor, RequestOptions } from '../src/api/types';

const template = JSON.parse(readFileSync(new URL('../../../backend/shiftly/checklists/template.json', import.meta.url), 'utf8'));
const blank = (walkthrough: Walkthrough = 'opening') => ({ userId: 11, storeId: 7, date: '2026-11-28', walkthrough, version: 0, templateVersion: 1, template,
  checkedIds: [], shift: walkthrough === 'daily' ? 'Old mid shift' : walkthroughLabel(walkthrough), notes: Object.fromEntries(template.sections.flatMap((section: {noteFields: {id: string}[]}) => section.noteFields.map(field => [field.id, '']))),
  tastings: Array.from({length: 3}, () => ({flavor: '', consistency: '', notes: ''})), updatedAt: null, updatedBy: null, completedAt: null, reportId: null });

test('personal checklist rejects mismatched actor, store, date and invalid shapes', () => {
  const parse = (value: unknown) => parseChecklist(value, 7, '2026-11-28', 11, 'opening');
  assert.equal(parse(blank()).template.sections.flatMap(s => s.items).length, 31);
  for (const change of [{userId: 12}, {storeId: 8}, {date: '2026-11-29'}, {version: -1}, {version: 1},
    {checkedIds: ['unknown']}, {checkedIds: ['store-glass', 'store-glass']}, {tastings: []}, {notes: {}},
    {templateVersion: 2}, {walkthrough: 'midday'}, {walkthrough: 'unknown'}, {shift: 'Closing'}, {updatedBy: {userId: 12, displayName: 'Other'}}]) assert.throws(() => parse({...blank(), ...change}));
  assert.equal(parse({...blank(), notes: {...blank().notes, handoff: '🍨'.repeat(2000)}}).notes.handoff.length, 4000);
});

test('checklist uses local calendar and manager or owner role routes', () => {
  assert.equal(localDate(new Date(2026, 0, 2, 23, 59)), '2026-01-02');
  for (const role of ['crew','production','admin','manager','owner']) {
    const actor: Actor = {userId: 11, storeId: 7, businessId: 1, role, username: 'test', displayName: 'Test', provenance: 'named', capabilities: []};
    assert.equal(Boolean(savedRoute('/checklists', {}, actor)), ['manager','owner'].includes(role));
    assert.equal(allowedChecklistRole(role), ['manager','owner'].includes(role));
  }
  const destination = appTarget({pathname: '/today'}, undefined, {pathname: '/checklists'});
  assert.equal(appParent(destination.params?.appTrail, {pathname: '/today'}).pathname, '/today');
});

test('toggle and retry keep one stable mutation with account preconditions', async () => {
  const record = parseChecklist(blank(), 7, '2026-11-28', 11, 'opening');
  const checked = toggled(editableFields(record), 'store-glass');
  assert.deepEqual(toggled(checked, 'store-glass').checkedIds, []);
  const mutation = prepareMutation(record, checked);
  assert.match(mutation.requestId, /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/);
  const calls: RequestOptions[] = [];
  const request = async <T,>(_path: string, options: RequestOptions = {}): Promise<T> => {
    calls.push(options);
    return (options.method === 'POST' ? {...record, ...checked, version: 1, updatedAt: '2026-11-28T12:00:00Z', updatedBy: {userId: 11, displayName: 'Test'}} : record) as T;
  };
  await loadChecklist(request, 7, '2026-11-28', 11, 'opening');
  await saveChecklist(request, mutation, 11);
  await saveChecklist(request, mutation, 11);
  assert.deepEqual(calls.map(call => call.expectedActor), Array(3).fill({userId: 11, storeId: 7}));
  assert.deepEqual(calls[0]!.query, {date: '2026-11-28', walkthrough: 'opening'});
  assert.equal(calls[1]!.body!.walkthrough, 'opening');
  assert.equal(calls[1]!.body!.requestId, calls[2]!.body!.requestId);
});


test('tapping a full server record sends only editable fields and trusted mutation context', async () => {
  const record = parseChecklist(blank(), 7, '2026-11-28', 11, 'opening');
  // The screen passes its full record, which includes display-only server metadata.
  const desired = toggled(record, 'store-glass');
  const mutation = prepareMutation(record, desired);
  const allowed = ['checkedIds', 'date', 'expectedStoreId', 'notes', 'requestId', 'tastings', 'version', 'walkthrough'].sort();
  assert.deepEqual(Object.keys(mutation).sort(), allowed);
  assert.deepEqual(mutation.checkedIds, ['store-glass']);
  assert.equal(mutation.expectedStoreId, 7);
  assert.equal(mutation.version, 0);
  const withExtraContext = { ...desired, userId: 999, expectedStoreId: 99, version: 999, walkthrough: 'closing', shift: 'not sent', requestId: 'not-the-new-request' };
  const isolated = prepareMutation(record, withExtraContext);
  assert.deepEqual(Object.keys(isolated).sort(), allowed);
  assert.equal(isolated.expectedStoreId, 7);
  assert.equal(isolated.version, 0);
  assert.equal(isolated.walkthrough, 'opening');
  assert.notEqual(isolated.requestId, withExtraContext.requestId);
  let sent: RequestOptions | undefined;
  await saveChecklist(async <T,>(_path: string, options?: RequestOptions) => {
    sent = options;
    return { ...record, checkedIds: ['store-glass'], version: 1, updatedAt: '2026-11-28T12:00:00Z',
      updatedBy: { userId: 11, displayName: 'Test' } } as T;
  }, mutation, 11);
  assert.deepEqual(Object.keys(sent!.body!).sort(), allowed);
});


const completedAt = '2026-11-28T13:00:00Z';
const reportId = '01111111-1111-4111-8111-111111111111';
const ready = () => ({...blank(), version: 31, checkedIds: template.sections.flatMap((section: {items: {id: string}[]}) => section.items.map(item => item.id)),
  updatedAt: '2026-11-28T12:00:00Z', updatedBy: {userId: 11, displayName: 'Test'}, shift: 'Opening'});
const finished = () => ({...ready(), version: 32, updatedAt: completedAt, completedAt, reportId});
const summary = () => ({id: reportId, storeId: 7, userId: 11, date: '2026-11-28', walkthrough: 'opening' as const, managerName: 'Test',
  shift: 'Opening', completedAt, checkedCount: 31, totalCount: 31});

test('completion sends only date/version/store/correlation, is retryable, and requires all saved checks', async () => {
  const parsed = parseChecklist(ready(), 7, '2026-11-28', 11, 'opening');
  const done = parseChecklist(finished(), 7, '2026-11-28', 11, 'opening');
  assert.throws(() => prepareCompletion(parseChecklist(blank(), 7, '2026-11-28', 11, 'opening')));
  assert.throws(() => prepareCompletion(done));
  assert.throws(() => prepareMutation(done, done));
  for (const change of [{reportId: null}, {completedAt: null}, {completedAt: undefined}, {completedAt: 'bogus'}, {reportId: 'bad'},
    {checkedIds: parsed.checkedIds.slice(1)}]) assert.throws(() => parseChecklist({...finished(), ...change}, 7, '2026-11-28', 11, 'opening'));
  const completion = prepareCompletion(parsed);
  assert.deepEqual(Object.keys(completion).sort(), ['date', 'expectedStoreId', 'requestId', 'version', 'walkthrough']);
  assert.equal(completion.version, parsed.version);
  assert.equal(completion.date, parsed.date);
  assert.equal(completion.walkthrough, 'opening');
  assert.match(completion.requestId, /^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/);
  const calls: {path: string; options: RequestOptions}[] = [];
  const request = async <T,>(path: string, options: RequestOptions = {}): Promise<T> => {
    calls.push({path, options}); return finished() as T;
  };
  assert.equal((await completeChecklist(request, completion, 11)).reportId, reportId);
  await completeChecklist(request, completion, 11);
  for (const {path, options} of calls) {
    assert.equal(path, '/checklists/daily/complete');
    assert.equal(options.method, 'POST');
    assert.deepEqual(options.expectedActor, {storeId: 7, userId: 11});
    assert.deepEqual(options.body, completion);
  }
  await assert.rejects(completeChecklist(async <T,>() => ({...finished(), version: 31} as T), completion, 11));
  await assert.rejects(completeChecklist(async <T,>() => ({...ready(), version: 32} as T), completion, 11));
});

test('report reads validate record author and store separately from viewing actor', async () => {
  const page = {items: [summary()], nextCursor: 'page-two'};
  assert.equal(parseChecklistReportPage(page, 7).items[0]!.userId, 11);
  for (const change of [{id: 'bad'}, {storeId: 8}, {userId: 0}, {checkedCount: 30}, {walkthrough: 'overnight'}, {shift: 'Midday'}, {date: '2026-02-30'}, {completedAt: null}]) {
    assert.throws(() => parseChecklistReportPage({...page, items: [{...summary(), ...change}]}, 7));
  }
  assert.throws(() => parseChecklistReportPage({...page, items: [summary(), summary()]}, 7));
  const calls: {path: string; options: RequestOptions}[] = [];
  const request = async <T,>(path: string, options: RequestOptions = {}): Promise<T> => {
    calls.push({path, options}); return (path.endsWith('/reports') ? page : finished()) as T;
  };
  const result = await loadChecklistReports(request, 7, 25, 'page-two');
  assert.equal(result.nextCursor, 'page-two');
  assert.deepEqual(calls[0], {path: '/checklists/reports', options: {expectedActor: {userId: 25, storeId: 7}, query: {cursor: 'page-two'}}});
  assert.equal((await loadChecklistReport(request, result.items[0]!, 7, 25)).userId, 11);
  assert.deepEqual(calls[1], {path: '/checklists/reports/' + reportId, options: {expectedActor: {userId: 25, storeId: 7}}});
  for (const change of [{userId: 25}, {storeId: 8}, {date: '2026-11-29'}, {reportId: '22222222-2222-4222-8222-222222222222'}, {shift: 'Closing'}, {walkthrough: 'midday', shift: 'Midday'}]) {
    await assert.rejects(loadChecklistReport(async <T,>() => ({...finished(), ...change} as T), summary(), 7, 25));
  }
});


test('day overview requires three distinct walkthroughs, allows only existing legacy, and validates identity and status', async () => {
  const initial = { storeId: 7, userId: 11, date: '2026-11-28',
    walkthroughs: walkthroughKinds.map(walkthrough => checklistStatus(parseChecklist(blank(walkthrough), 7, '2026-11-28', 11, walkthrough))) };
  const parsed = parseChecklistDay(initial, 7, '2026-11-28', 11);
  assert.throws(() => parseChecklist(blank('daily'), 7, '2026-11-28', 11, 'daily'));
  assert.equal(parseChecklist({...blank('daily'), version: 1, updatedAt: completedAt, updatedBy: {userId: 11, displayName: 'Test'}}, 7, '2026-11-28', 11, 'daily').shift, 'Old mid shift');
  assert.deepEqual(parsed.walkthroughs.map(item => item.walkthrough), walkthroughKinds);
  assert.equal(parseChecklistDay({...initial, walkthroughs: [...initial.walkthroughs,
    {...initial.walkthroughs[0], walkthrough: 'daily', version: 1}]}, 7, '2026-11-28', 11).walkthroughs.length, 4);
  for (const value of [{...initial, storeId: 8}, {...initial, userId: 12}, {...initial, date: '2026-11-29'},
    {...initial, walkthroughs: initial.walkthroughs.slice(0, 2)},
    {...initial, walkthroughs: [initial.walkthroughs[0], initial.walkthroughs[0], initial.walkthroughs[2]]},
    {...initial, walkthroughs: [...initial.walkthroughs, {...initial.walkthroughs[0], walkthrough: 'daily'}]},
    {...initial, walkthroughs: [{...initial.walkthroughs[0], checkedCount: 1}, ...initial.walkthroughs.slice(1)]},
    {...initial, walkthroughs: [{...initial.walkthroughs[0], version: 1, completedAt, reportId}, ...initial.walkthroughs.slice(1)]}]) {
    assert.throws(() => parseChecklistDay(value, 7, '2026-11-28', 11));
  }
  const calls: unknown[] = [];
  await loadChecklistDay(async <T,>(path: string, options?: RequestOptions) => { calls.push({path, options}); return initial as T; }, 7, '2026-11-28', 11);
  assert.deepEqual(calls, [{path: '/checklists/day', options: {query: {date: '2026-11-28'}, expectedActor: {storeId: 7, userId: 11}}}]);
  const saved = parseChecklist({...blank('midday'), version: 1, updatedAt: completedAt, updatedBy: {userId: 11, displayName: 'Test'}}, 7, '2026-11-28', 11, 'midday');
  const mutation = prepareMutation(saved, saved);
  assert.equal(mutation.walkthrough, 'midday');
  await assert.rejects(saveChecklist(async <T,>() => ({...ready(), version: 2} as T), mutation, 11));
});

test('report groups are ordered by date then walkthrough even when submissions complete out of order', () => {
  const items = [
    {...summary(), walkthrough: 'closing' as const, shift: 'Closing', id: '11111111-1111-4111-8111-111111111111'},
    {...summary(), date: '2026-11-27', id: '22222222-2222-4222-8222-222222222222'},
    {...summary(), walkthrough: 'daily' as const, shift: 'Old closing', id: '33333333-3333-4333-8333-333333333333'},
    summary(),
    {...summary(), walkthrough: 'midday' as const, shift: 'Midday', id: '44444444-4444-4444-8444-444444444444'},
  ];
  const groups = groupedChecklistReports(parseChecklistReportPage({items, nextCursor: null}, 7).items);
  assert.deepEqual(groups.map(group => group.date), ['2026-11-28', '2026-11-27']);
  assert.deepEqual(groups[0]!.items.map(item => item.walkthrough), ['opening', 'midday', 'closing', 'daily']);
  assert.equal(walkthroughLabel('daily'), 'Earlier walkthrough');
});
