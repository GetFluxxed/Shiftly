import template from '../../../../backend/shiftly/checklists/template.json';
import type { Actor, RequestOptions } from '../../src/api/types';
import { ApiError } from '../../src/api/client';
import { checklistStatus, walkthroughKinds, walkthroughLabel, type Checklist, type ChecklistCompletion, type ChecklistMutation, type Walkthrough } from '../../src/checklists/api';

export function checklistFixture(actor: Actor) {
  const requests: { requestId?: string; method: string; path: string; walkthrough?: Walkthrough }[] = [];
  let failed = false;
  let completionFailed = false;
  let release: (() => void) | undefined;
  const params = new URL(location.href).searchParams;
  const mode = params.get('checklist-save');
  const completionMode = params.get('checklist-complete');
  const validKind = (kind: unknown): kind is Walkthrough => kind === 'daily' || walkthroughKinds.some(value => value === kind);
  const total = template.sections.flatMap(section => section.items).length;
  const key = (date: string, walkthrough: Walkthrough) => `checklist.fixture:${actor.role}:${actor.storeId}:${date}:${walkthrough}`;
  const readRecord = (date: string, walkthrough: Walkthrough): Checklist | undefined => {
    const saved = sessionStorage.getItem(key(date, walkthrough));
    return saved ? JSON.parse(saved) : undefined;
  };
  const blank = (date: string, walkthrough: Walkthrough): Checklist => ({
    userId: actor.userId, storeId: actor.storeId, date, walkthrough, version: 0, templateVersion: 1,
    template: template as Checklist['template'], checkedIds: [], shift: walkthrough === 'daily' ? '' : walkthroughLabel(walkthrough),
    notes: Object.fromEntries(template.sections.flatMap(section => section.noteFields.map(field => [field.id, '']))) as Checklist['notes'],
    tastings: Array.from({ length: 3 }, () => ({ flavor: '', consistency: '', notes: '' })),
    updatedAt: null, updatedBy: null, completedAt: null, reportId: null,
  });
  const savedRecords = (): Checklist[] => {
    const records: Checklist[] = [];
    for (let index = 0; index < sessionStorage.length; index++) {
      const storageKey = sessionStorage.key(index);
      if (storageKey && /^checklist\.fixture:[^:]+:\d+:\d{4}-\d{2}-\d{2}:(opening|midday|closing|daily)$/.test(storageKey)) {
        const value = JSON.parse(sessionStorage.getItem(storageKey)!);
        if (value.storeId === actor.storeId && value.completedAt && value.reportId) records.push(value);
      }
    }
    return records.sort((a, b) => b.date.localeCompare(a.date) || b.completedAt!.localeCompare(a.completedAt!)
      || b.reportId!.localeCompare(a.reportId!));
  };
  return {
    requests,
    release: () => release?.(),
    async send<T>(path: string, options: RequestOptions = {}): Promise<T> {
      if (!['manager', 'owner'].includes(actor.role)) throw new ApiError('Manager access required.', 403, 'permission_denied');
      if (options.expectedActor?.userId !== actor.userId || options.expectedActor.storeId !== actor.storeId) {
        throw new ApiError('Checklist actor changed.', 403, 'permission_denied');
      }
      const mutation = options.body as ChecklistMutation | ChecklistCompletion | undefined;
      const requestedKind = options.query?.walkthrough || mutation?.walkthrough;
      requests.push({ path, method: options.method || 'GET', requestId: mutation?.requestId,
        ...(validKind(requestedKind) ? { walkthrough: requestedKind } : {}) });
      if (path.startsWith('/checklists/reports')) {
        if (!actor.capabilities.includes('reports.view')) throw new ApiError('Reports access required.', 403, 'permission_denied');
        if (options.method === 'POST' || mutation) throw new ApiError('Invalid read.', 400, 'validation_failed');
        const records = savedRecords();
        if (path === '/checklists/reports') {
          const offset = options.query?.cursor ? Number(options.query.cursor) : 0;
          return { items: records.slice(offset, offset + 50).map(record => ({
            id: record.reportId, storeId: record.storeId, userId: record.userId, date: record.date, walkthrough: record.walkthrough,
            managerName: record.updatedBy!.displayName, shift: record.shift, completedAt: record.completedAt,
            checkedCount: record.checkedIds.length, totalCount: total,
          })), nextCursor: records.length > offset + 50 ? String(offset + 50) : null } as T;
        }
        const found = records.find(record => path === `/checklists/reports/${record.reportId}`);
        if (!found) throw new ApiError('Report not found.', 404, 'not_found');
        return found as T;
      }
      const date = options.query?.date || mutation?.date;
      if (!date) throw new ApiError('Date required.', 400, 'validation_failed');
      if (path === '/checklists/day') {
        if (options.method === 'POST' || mutation || requestedKind) throw new ApiError('Invalid day read.', 400, 'validation_failed');
        const records = walkthroughKinds.map(kind => readRecord(date, kind) || blank(date, kind));
        const earlier = readRecord(date, 'daily');
        if (earlier) records.push(earlier);
        return { storeId: actor.storeId, userId: actor.userId, date, walkthroughs: records.map(checklistStatus) } as T;
      }
      const completing = path === '/checklists/daily/complete';
      if (!completing && path !== '/checklists/daily') throw new ApiError('Unknown checklist path.', 404, 'not_found');
      if (!validKind(requestedKind)) throw new ApiError('Walkthrough required.', 400, 'validation_failed');
      const storageKey = key(date, requestedKind);
      const stored = readRecord(date, requestedKind);
      if (requestedKind === 'daily' && !stored) throw new ApiError('Earlier walkthrough not found.', 404, 'not_found');
      const current = stored || blank(date, requestedKind);
      if (options.method !== 'POST' && !completing) return current as T;
      const allowed = (completing ? ['date', 'expectedStoreId', 'requestId', 'version', 'walkthrough']
        : ['checkedIds', 'date', 'expectedStoreId', 'notes', 'requestId', 'tastings', 'version', 'walkthrough']).sort();
      if (options.method !== 'POST' || !mutation || mutation.expectedStoreId !== actor.storeId
        || Object.keys(mutation).sort().join(',') !== allowed.join(',')) {
        throw new ApiError('Invalid checklist request fields.', 400, 'validation_failed');
      }
      if ((completing ? completionMode === 'pending' && !completionFailed : mode === 'pending' && !failed)) {
        if (completing) completionFailed = true;
        else failed = true;
        await new Promise<void>(resolve => { release = resolve; });
      }
      const replay = sessionStorage.getItem(`${storageKey}:${mutation.requestId}`);
      if (replay) {
        const previous = JSON.parse(replay);
        if (previous.path !== path || previous.body !== JSON.stringify(mutation)) throw new ApiError('Request changed.', 409, 'state_conflict');
        return previous.result as T;
      }
      if (!completing && mode === 'conflict' && !failed) {
        failed = true;
        sessionStorage.setItem(storageKey, JSON.stringify({ ...current, version: current.version + 1, checkedIds: ['store-glass'], updatedAt: new Date().toISOString(), updatedBy: { userId: actor.userId, displayName: actor.displayName } }));
        throw new ApiError('Changed on another device.', 409, 'stale_record');
      }
      if (current.version !== mutation.version) throw new ApiError('Changed on another device.', 409, 'stale_record');
      if (current.completedAt || completing && current.checkedIds.length !== total) throw new ApiError('Checklist cannot be changed.', 409, 'state_conflict');
      const now = new Date().toISOString();
      const saved = { ...current, version: current.version + 1, updatedAt: now,
        updatedBy: { userId: actor.userId, displayName: actor.displayName } };
      if (completing) {
        saved.completedAt = now;
        saved.reportId = crypto.randomUUID();
      } else {
        const { checkedIds, notes, tastings } = mutation as ChecklistMutation;
        Object.assign(saved, { checkedIds, notes, tastings });
      }
      sessionStorage.setItem(storageKey, JSON.stringify(saved));
      sessionStorage.setItem(`${storageKey}:${mutation.requestId}`, JSON.stringify({ path, body: JSON.stringify(mutation), result: saved }));
      if (completing && completionMode === 'uncertain' && !completionFailed) {
        completionFailed = true; throw new ApiError('Completion not confirmed.');
      }
      if (!completing && mode === 'uncertain' && !failed) { failed = true; throw new ApiError('Save not confirmed.'); }
      return saved as T;
    },
  };
}
