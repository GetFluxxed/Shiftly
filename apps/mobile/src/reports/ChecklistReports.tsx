import Ionicons from '@expo/vector-icons/Ionicons';
import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { allowedChecklistRole, groupedChecklistReports, loadChecklistReport, loadChecklistReports, walkthroughLabel, type ChecklistReportSummary } from '@/src/checklists/api';
import { useSession } from '@/src/session/SessionProvider';
import { CompactAction } from '@/src/ui/CompactAction';
import { Body, Button, Card, EmptyState, Heading, Loading, Notice, Pill, layout } from '@/src/ui/components';
import { Sheet } from '@/src/ui/Sheet';
import { Text } from '@/src/ui/Typography';
import { colors, friendlyDate } from '@/src/ui/theme';
import { useLoaderResource } from '@/src/ui/useResource';

export function ChecklistReports({ active = true }: { active?: boolean }) {
  const { actor, revision } = useSession();
  if (!actor || !allowedChecklistRole(actor.role) || !actor.capabilities.includes('reports.view')) {
    return <Notice message="Your account cannot view checklist reports for this store." kind="error" />;
  }
  return <ChecklistInbox key={`${revision}:${actor.userId}:${actor.storeId}`}
    userId={actor.userId} storeId={actor.storeId} active={active} />;
}

function ChecklistInbox({ active, userId, storeId }: { active: boolean; userId: number; storeId: number }) {
  const { request } = useSession();
  const [cursor, setCursor] = useState('');
  const [selected, setSelected] = useState<ChecklistReportSummary | null>(null);
  const resource = useLoaderResource(useCallback(
    () => loadChecklistReports(request, storeId, userId, cursor),
    [request, storeId, userId, cursor]), active);

  useEffect(() => { if (!active) setSelected(null); }, [active]);
  const changePage = (value: string) => { setSelected(null); setCursor(value); };
  return <View style={styles.list}>
    <View style={styles.sectionHeader}>
      <View style={styles.titleRow}>
        <Heading>Checklist reports</Heading>
        {resource.data ? <Pill label={String(resource.data.items.length)} /> : null}
      </View>
      <CompactAction label="Refresh checklist reports" icon="refresh-outline" variant="quiet"
        loading={resource.loading} onPress={() => { setSelected(null); void resource.refresh({ preserveData: true }); }} />
    </View>
    {resource.loading && !resource.data ? <Card><Loading label="Opening checklist reports…" /></Card>
      : resource.error ? <Card><Notice message={resource.error} kind="error" />
        <Button title="Retry checklist reports" variant="secondary" onPress={() => { void resource.refresh(); }} /></Card>
      : !resource.data?.items.length ? <Card><EmptyState icon="clipboard-outline" title="No checklist reports"
        description="Completed daily manager walkthroughs appear here. Drafts stay in Checklists." /></Card>
      : <View style={styles.dayList}>{groupedChecklistReports(resource.data.items).map(group =>
        <View key={group.date} style={styles.dateGroup} testID={`checklist-report-date-${group.date}`}>
          <View style={styles.dayHeader}>
            <Text accessibilityRole="header" style={styles.groupDate}>{reportDate(group.date)}</Text>
            <Text style={styles.dayCount}>{group.items.length} {group.items.length === 1 ? 'report' : 'reports'}</Text>
          </View>
          {group.items.map(item => <Pressable key={item.id}
            accessibilityRole="button" accessibilityState={{ selected: selected?.id === item.id }}
            accessibilityLabel={`Checklist report, ${item.date}, ${item.managerName}, ${walkthroughLabel(item.walkthrough)}, ${item.checkedCount} of ${item.totalCount} complete`}
            onPress={() => setSelected(item)}
            style={({ pressed }) => [styles.row, selected?.id === item.id && styles.selected, pressed && styles.pressed]}>
            <Ionicons name="checkmark-circle-outline" size={18} color={colors.success} accessible={false} />
            <View style={layout.flex}>
              <View style={styles.rowHeading}>
                <Text style={styles.walkthrough}>{walkthroughLabel(item.walkthrough)}</Text>
                <Text style={styles.time}>{new Date(item.completedAt).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}</Text>
              </View>
              <Text style={styles.name}>{item.managerName}</Text>
              {item.walkthrough === 'daily' && item.shift ? <Text style={styles.meta}>Recorded shift: {item.shift}</Text> : null}
            </View>
            <Ionicons name="chevron-forward" size={16} color={colors.primary} accessible={false} />
          </Pressable>)}
        </View>)}</View>}
    {resource.data?.nextCursor ? <Button title="Next page" variant="secondary" disabled={resource.loading}
      onPress={() => changePage(resource.data!.nextCursor!)} /> : null}
    {cursor ? <Button title="Back to first page" variant="quiet" disabled={resource.loading}
      onPress={() => changePage('')} /> : null}
    {active && selected ? <Sheet title="Checklist report" closeLabel="Close checklist report"
      testID="checklist-report-modal" onClose={() => setSelected(null)}>
      <ChecklistReportDetail key={selected.id} summary={selected} storeId={storeId} userId={userId} />
    </Sheet> : null}
  </View>;
}

function reportDate(value: string): string {
  const [year, month, day] = value.split('-').map(Number);
  return new Date(year!, month! - 1, day!).toLocaleDateString(undefined,
    { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
}

function ChecklistReportDetail({ summary, storeId, userId }: { summary: ChecklistReportSummary; storeId: number; userId: number }) {
  const { request } = useSession();
  const resource = useLoaderResource(useCallback(
    () => loadChecklistReport(request, summary, storeId, userId), [request, storeId, userId, summary]));
  if (resource.loading) return <Loading label="Opening checklist report…" />;
  if (resource.error || !resource.data) return <View style={layout.smallGap}>
    <Notice message={resource.error || 'This report is unavailable.'} kind="error" />
    <Button title="Retry checklist report" variant="secondary" onPress={() => { void resource.refresh(); }} />
  </View>;
  const item = resource.data;
  return <View style={styles.detail}>
    <View style={styles.summary}>
      <View style={layout.flex}>
        <Text accessibilityRole="header" style={styles.detailTitle}>{item.template.title}</Text>
        <Body muted>{item.date} · {summary.managerName}</Body>
        <Body muted>Walkthrough: {walkthroughLabel(item.walkthrough)}</Body>
        {item.walkthrough === 'daily' && item.shift ? <Body muted>Recorded shift: {item.shift}</Body> : null}
        <Body muted>Completed {friendlyDate(summary.completedAt)}</Body>
      </View>
      <Pill label={`${summary.checkedCount}/${summary.totalCount} checked`} />
    </View>
    {item.template.sections.map(section => {
      const notes = section.noteFields.filter(field => item.notes[field.id].trim());
      const tastings = section.id === 'gelato' ? item.tastings.map((tasting, index) => ({ tasting, index }))
        .filter(({ tasting }) => Object.values(tasting).some(value => value.trim())) : [];
      if (!section.items.length && !notes.length && !tastings.length) return null;
      return <View key={section.id} style={styles.detailSection} testID={`checklist-report-section-${section.id}`}>
        <Heading>{section.title}</Heading>
        {section.items.map(field => <View key={field.id} style={styles.checkedItem}>
          <Ionicons name="checkmark-circle" size={19} color={colors.success} accessible={false} />
          <Text style={styles.itemText}>{field.label}</Text>
        </View>)}
        {notes.map(field => <View key={field.id} style={styles.note}>
          <Text style={styles.noteLabel}>{field.label}</Text><Body>{item.notes[field.id]}</Body>
        </View>)}
        {tastings.length ? <View style={styles.tastingLog}>
          <Text style={styles.noteLabel}>Tasting log</Text>
          {tastings.map(({ tasting, index }) => <View key={index} style={styles.note}>
            <Text style={styles.noteLabel}>Tasting {index + 1}</Text>
            {item.template.tastingFields.filter(field => tasting[field.id].trim()).map(field =>
              <View key={field.id} style={styles.tastingField}><Text style={styles.noteLabel}>{field.label}</Text><Body>{tasting[field.id]}</Body></View>)}
          </View>)}
        </View> : null}
      </View>;
    })}
  </View>;
}

const styles = StyleSheet.create({
  list: { width: '100%', gap: 8 },
  sectionHeader: { width: '100%', flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  titleRow: { flexGrow: 1, flexShrink: 1, minWidth: 0, flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8 },
  dayList: { width: '100%', gap: 12 },
  dateGroup: { width: '100%', borderWidth: 1, borderColor: colors.line, borderRadius: 14,
    backgroundColor: colors.card, overflow: 'hidden' },
  dayHeader: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between',
    gap: 6, paddingHorizontal: 12, paddingVertical: 10, backgroundColor: colors.soft },
  groupDate: { flexShrink: 1, color: colors.primary, fontSize: 14, lineHeight: 20, fontWeight: '700' },
  dayCount: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  row: { width: '100%', borderTopWidth: 1, borderTopColor: colors.line,
    paddingHorizontal: 12, paddingVertical: 10, minHeight: 64, flexDirection: 'row', alignItems: 'center', gap: 9 },
  selected: { backgroundColor: colors.blush },
  pressed: { opacity: 0.65 },
  rowHeading: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', justifyContent: 'space-between', columnGap: 10, rowGap: 2 },
  walkthrough: { flexShrink: 1, color: colors.primary, fontSize: 14, lineHeight: 20, fontWeight: '700' },
  time: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  name: { color: colors.muted, fontSize: 13, lineHeight: 19, marginTop: 1 },
  meta: { color: colors.muted, fontSize: 12, lineHeight: 17, marginTop: 2 },
  detail: { width: '100%', gap: 20 },
  summary: { width: '100%', flexDirection: 'row', flexWrap: 'wrap', alignItems: 'flex-start', gap: 8 },
  detailTitle: { color: colors.ink, fontSize: 20, lineHeight: 27, fontWeight: '700' },
  detailSection: { width: '100%', gap: 8, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 14 },
  checkedItem: { flexDirection: 'row', alignItems: 'flex-start', gap: 8, paddingVertical: 4 },
  itemText: { flex: 1, color: colors.ink, fontSize: 14, lineHeight: 21 },
  note: { backgroundColor: colors.soft, padding: 12, borderRadius: 10, gap: 4 },
  noteLabel: { color: colors.primary, fontSize: 13, fontWeight: '700' },
  tastingLog: { gap: 8 },
  tastingField: { gap: 2 },
});
