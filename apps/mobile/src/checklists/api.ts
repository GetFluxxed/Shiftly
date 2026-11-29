import { ApiError } from '../api/client';
import type { RequestOptions } from '../api/types';

export type NoteId = 'immediateAttention' | 'uniformFollowUp' | 'correctiveActions' | 'delegatedTasks' | 'handoff';
export type Tasting = { flavor: string; consistency: string; notes: string };
type Field<Id extends string = string> = { id: Id; label: string };
export type Section = { id: string; title: string; items: Field[]; noteFields: Field<NoteId>[] };
export type ChecklistTemplate = { version: 1; title: string; sections: Section[]; tastingFields: Field<keyof Tasting>[] };
export const walkthroughKinds = ['opening', 'midday', 'closing'] as const;
export type Walkthrough = typeof walkthroughKinds[number] | 'daily';
export const walkthroughLabel = (kind: Walkthrough): string => ({ opening: 'Opening', midday: 'Midday', closing: 'Closing', daily: 'Earlier walkthrough' }[kind]);
export type ChecklistFields = { checkedIds: string[]; notes: Record<NoteId, string>; tastings: Tasting[] };
export type Checklist = ChecklistFields & {
  userId: number; storeId: number; date: string; walkthrough: Walkthrough; shift: string; version: number; templateVersion: 1; template: ChecklistTemplate;
  updatedAt: string | null; updatedBy: { userId: number; displayName: string } | null;
  completedAt: string | null; reportId: string | null;
};
export type ChecklistCompletion = { expectedStoreId: number; date: string; walkthrough: Walkthrough; version: number; requestId: string };
export type ChecklistMutation = ChecklistFields & ChecklistCompletion;
export type WalkthroughStatus = { walkthrough: Walkthrough; version: number; checkedCount: number; totalCount: number; completedAt: string | null; reportId: string | null };
export type ChecklistDay = { storeId: number; userId: number; date: string; walkthroughs: WalkthroughStatus[] };
export type ChecklistReportSummary = { id: string; storeId: number; userId: number; date: string; walkthrough: Walkthrough; managerName: string; shift: string; completedAt: string; checkedCount: number; totalCount: number };
export type ChecklistReportPage = { items: ChecklistReportSummary[]; nextCursor: string | null };
type Request = <T>(path: string, options?: RequestOptions) => Promise<T>;
export const checklistPath = '/checklists/daily';
const reportPath = '/checklists/reports';
export const noteIds: NoteId[] = ['immediateAttention', 'uniformFollowUp', 'correctiveActions', 'delegatedTasks', 'handoff'];
export const tastingLimits = { flavor: 120, consistency: 300, notes: 600 };

export function localDate(now = new Date()): string {
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((value, i) => String(value).padStart(i === 0 ? 4 : 2, '0')).join('-');
}
export function dateLabel(date: string): string {
  const [year, month, day] = date.split('-').map(Number);
  return new Date(year!, month! - 1, day!).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' });
}
export function allowedChecklistRole(role: string | undefined) { return role === 'manager' || role === 'owner'; }

function verify(condition: unknown): asserts condition {
  if (!condition) throw new ApiError('This checklist response could not be verified. Reload before continuing.');
}
function obj(value: unknown): asserts value is Record<string, unknown> {
  verify(value && typeof value === 'object' && !Array.isArray(value));
}
function text(value: unknown, max: number) { return typeof value === 'string' && Array.from(value).length <= max; }
function uuid(value: unknown) { return typeof value === 'string' && /^[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}$/i.test(value); }
function timestamp(value: unknown) { return typeof value === 'string' && !Number.isNaN(Date.parse(value)); }
function calendarDate(value: unknown) {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
}
function validWalkthrough(value: unknown): value is Walkthrough {
  return value === 'daily' || walkthroughKinds.some(kind => kind === value);
}
function validShift(value: unknown, walkthrough: Walkthrough) {
  return text(value, 80) && (walkthrough === 'daily' || value === walkthroughLabel(walkthrough));
}
function fields(value: unknown): Field[] {
  verify(Array.isArray(value));
  return value.map(field => {
    obj(field); verify(typeof field.id === 'string' && /^[A-Za-z0-9_-]+$/.test(field.id) && text(field.label, 500) && field.label);
    return field as Field;
  });
}
function sameKeys(actual: string[], expected: string[]) {
  return actual.length === expected.length && new Set(actual).size === actual.length && expected.every(key => actual.includes(key));
}
export function parseChecklistDay(value: unknown, storeId: number, date: string, userId: number): ChecklistDay {
  obj(value);
  verify(value.storeId === storeId && value.userId === userId && value.date === date && Array.isArray(value.walkthroughs)
    && [3, 4].includes(value.walkthroughs.length));
  const walkthroughs = value.walkthroughs.map(status => {
    obj(status);
    verify(validWalkthrough(status.walkthrough) && Number.isSafeInteger(status.version) && Number(status.version) >= 0
      && Number.isSafeInteger(status.checkedCount) && Number(status.checkedCount) >= 0 && Number(status.checkedCount) <= 31
      && status.totalCount === 31);
    verify(status.version === 0 ? status.checkedCount === 0 && status.walkthrough !== 'daily' : true);
    verify(status.completedAt === null ? status.reportId === null
      : timestamp(status.completedAt) && uuid(status.reportId) && Number(status.version) > 0 && status.checkedCount === status.totalCount);
    return status as WalkthroughStatus;
  });
  verify(new Set(walkthroughs.map(status => status.walkthrough)).size === walkthroughs.length
    && walkthroughKinds.every(kind => walkthroughs.some(status => status.walkthrough === kind))
    && new Set(walkthroughs.map(status => status.reportId).filter(Boolean)).size === walkthroughs.filter(status => status.reportId).length);
  return { storeId, date, userId, walkthroughs };
}
export async function loadChecklistDay(request: Request, storeId: number, date: string, userId: number) {
  return parseChecklistDay(await request<unknown>('/checklists/day', { query: { date }, expectedActor: { userId, storeId } }), storeId, date, userId);
}
export function checklistStatus(record: Checklist): WalkthroughStatus {
  return { walkthrough: record.walkthrough, version: record.version, checkedCount: record.checkedIds.length,
    totalCount: record.template.sections.reduce((n, section) => n + section.items.length, 0),
    completedAt: record.completedAt, reportId: record.reportId };
}
export function parseChecklist(value: unknown, storeId: number, date: string, userId: number, walkthrough: Walkthrough): Checklist {
  obj(value);
  verify(value.userId === userId && value.storeId === storeId && value.date === date && Number.isSafeInteger(value.version) && Number(value.version) >= 0
    && value.templateVersion === 1 && validWalkthrough(walkthrough) && value.walkthrough === walkthrough && validShift(value.shift, walkthrough)
    && (walkthrough !== 'daily' || Number(value.version) > 0));
  obj(value.template);
  const template = value.template;
  verify(template.version === 1 && text(template.title, 120) && Array.isArray(template.sections) && template.sections.length === 6);
  const sections = template.sections.map(section => {
    obj(section); verify(typeof section.id === 'string' && text(section.title, 120));
    return { id: section.id, title: section.title as string, items: fields(section.items), noteFields: fields(section.noteFields) };
  });
  const ids = sections.flatMap(section => section.items.map(item => item.id));
  verify(new Set(sections.map(section => section.id)).size === 6 && ids.length === 31 && new Set(ids).size === 31
    && sameKeys(sections.flatMap(section => section.noteFields.map(field => field.id)), noteIds));
  const tastingFields = fields(template.tastingFields);
  verify(sameKeys(tastingFields.map(field => field.id), Object.keys(tastingLimits)));
  verify(Array.isArray(value.checkedIds) && new Set(value.checkedIds).size === value.checkedIds.length
    && value.checkedIds.every(id => typeof id === 'string' && ids.includes(id)));
  obj(value.notes); verify(sameKeys(Object.keys(value.notes), noteIds) && Object.values(value.notes).every(note => text(note, 2000)));
  verify(Array.isArray(value.tastings) && value.tastings.length === 3);
  value.tastings.forEach(tasting => {
    obj(tasting); verify(sameKeys(Object.keys(tasting), Object.keys(tastingLimits)) && Object.entries(tastingLimits).every(([key, limit]) => text(tasting[key], limit)));
  });
  verify(value.updatedAt === null || timestamp(value.updatedAt));
  if (value.updatedBy !== null) {
    obj(value.updatedBy); verify(value.updatedBy.userId === userId && typeof value.updatedBy.displayName === 'string');
  }
  verify(value.version === 0 ? value.updatedAt === null && value.updatedBy === null
    : value.updatedAt !== null && value.updatedBy !== null);
  verify(value.completedAt === null ? value.reportId === null
    : timestamp(value.completedAt) && uuid(value.reportId) && Number(value.version) > 0 && value.checkedIds.length === ids.length);
  return value as Checklist;
}
export function editableFields(record: ChecklistFields): ChecklistFields {
  return { checkedIds: record.checkedIds, notes: record.notes, tastings: record.tastings };
}
export function toggled(record: ChecklistFields, id: string): ChecklistFields {
  return { ...editableFields(record), checkedIds: record.checkedIds.includes(id) ? record.checkedIds.filter(value => value !== id) : [...record.checkedIds, id] };
}
function correlationId(): string {
  // Correlation ID only; server scopes and deduplicates by authenticated identity.
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
    const n = Math.floor(Math.random() * 16); return (c === 'x' ? n : (n & 3) | 8).toString(16);
  });
}
export function prepareMutation(record: Checklist, desired: ChecklistFields): ChecklistMutation {
  verify(record.completedAt === null);
  // TypeScript accepts a full server record as ChecklistFields; select fields
  // explicitly so display metadata cannot leak into the strict save contract.
  return { ...editableFields(desired), expectedStoreId: record.storeId, date: record.date, walkthrough: record.walkthrough, version: record.version, requestId: correlationId() };
}
export async function loadChecklist(request: Request, storeId: number, date: string, userId: number, walkthrough: Walkthrough) {
  return parseChecklist(await request<unknown>(checklistPath, { query: { date, walkthrough }, expectedActor: { userId, storeId } }), storeId, date, userId, walkthrough);
}
export async function saveChecklist(request: Request, mutation: ChecklistMutation, userId: number) {
  const saved = parseChecklist(await request<unknown>(checklistPath, { method: 'POST', body: mutation, expectedActor: { userId, storeId: mutation.expectedStoreId },
    uncertainMessage: 'We could not confirm this change. Retry the same save to recover its result.' }), mutation.expectedStoreId, mutation.date, userId, mutation.walkthrough);
  verify(saved.version === mutation.version + 1 && saved.completedAt === null);
  return saved;
}

export function prepareCompletion(record: Checklist): ChecklistCompletion {
  verify(record.completedAt === null && record.version > 0
    && record.checkedIds.length === record.template.sections.reduce((n, section) => n + section.items.length, 0));
  return { expectedStoreId: record.storeId, date: record.date, walkthrough: record.walkthrough, version: record.version, requestId: correlationId() };
}
export async function completeChecklist(request: Request, completion: ChecklistCompletion, userId: number) {
  const result = parseChecklist(await request<unknown>(`${checklistPath}/complete`, { method: 'POST', body: completion,
    expectedActor: { userId, storeId: completion.expectedStoreId },
    uncertainMessage: 'We could not confirm completion. Retry the same request to recover its result.' }),
    completion.expectedStoreId, completion.date, userId, completion.walkthrough);
  verify(result.version === completion.version + 1 && result.completedAt !== null && result.reportId !== null);
  return result;
}
export function parseChecklistReportPage(value: unknown, storeId: number): ChecklistReportPage {
  obj(value);
  verify(Array.isArray(value.items) && value.items.length <= 50 && (value.nextCursor === null || (typeof value.nextCursor === 'string' && value.nextCursor.length > 0)));
  const items = value.items.map(item => {
    obj(item);
    verify(uuid(item.id) && item.storeId === storeId && Number.isSafeInteger(item.userId) && Number(item.userId) > 0
      && calendarDate(item.date) && typeof item.managerName === 'string' && validWalkthrough(item.walkthrough) && validShift(item.shift, item.walkthrough) && timestamp(item.completedAt)
      && item.checkedCount === 31 && item.totalCount === 31);
    return item as ChecklistReportSummary;
  });
  verify(new Set(items.map(item => item.id)).size === items.length);
  return { items, nextCursor: value.nextCursor } as ChecklistReportPage;
}
export async function loadChecklistReports(request: Request, storeId: number, userId: number, cursor = '') {
  return parseChecklistReportPage(await request<unknown>(reportPath, { ...(cursor ? { query: { cursor } } : {}),
    expectedActor: { userId, storeId } }), storeId);
}
export async function loadChecklistReport(request: Request, summary: ChecklistReportSummary, storeId: number, userId: number) {
  verify(uuid(summary.id) && summary.storeId === storeId);
  const result = parseChecklist(await request<unknown>(`${reportPath}/${summary.id}`, { expectedActor: { userId, storeId } }),
    storeId, summary.date, summary.userId, summary.walkthrough);
  verify(result.reportId === summary.id && result.completedAt !== null && Date.parse(result.completedAt) === Date.parse(summary.completedAt)
    && result.shift === summary.shift);
  return result;
}

export function groupedChecklistReports(items: ChecklistReportSummary[]) {
  const order: Walkthrough[] = [...walkthroughKinds, 'daily'];
  const sorted = [...items].sort((a, b) => b.date.localeCompare(a.date)
    || order.indexOf(a.walkthrough) - order.indexOf(b.walkthrough)
    || Date.parse(b.completedAt) - Date.parse(a.completedAt) || b.id.localeCompare(a.id));
  const groups: { date: string; items: ChecklistReportSummary[] }[] = [];
  for (const item of sorted) {
    const last = groups.at(-1);
    if (last?.date === item.date) last.items.push(item);
    else groups.push({ date: item.date, items: [item] });
  }
  return groups;
}
