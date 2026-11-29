import React, { useEffect, useRef } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { Text } from '../ui/Typography';
import { Body, Button, Card, EmptyState, Heading, Loading, Notice, Pill, layout } from '../ui/components';
import { CompactAction } from '../ui/CompactAction';
import { Sheet } from '../ui/Sheet';
import { colors, friendlyDate } from '../ui/theme';
import { useResource } from '../ui/useResource';
import { useRememberedState } from '../restoration/WorkspaceProvider';

export type ShiftReport = {
  id: string; employee: string; shift: string; notes: string; date: string;
  status: string; error?: string | null; storeId: number; storeName: string;
  briefing?: { summary: string; wins: string[]; risks: string[]; follow_up: string } | null;
};

export function ShiftReports({ active = true, refreshKey = 0 }: { active?: boolean; refreshKey?: number }) {
  const resource = useResource<{ reports: ShiftReport[] }>('/reports');
  const [selected, setSelected] = useRememberedState<string | null>('reports.shift.selected', null);
  const lastRefreshKey = useRef(refreshKey);
  useEffect(() => {
    if (lastRefreshKey.current === refreshKey) return;
    lastRefreshKey.current = refreshKey;
    void resource.refresh({ preserveData: true });
  }, [refreshKey, resource.refresh]);
  const [limit, setLimit] = useRememberedState('reports.shift.limit', 30);
  const reports = resource.data?.reports || [];
  const report = reports.find(item => item.id === selected);
  useEffect(() => {
    if (!resource.loading && resource.data && selected && !report) setSelected(null);
  }, [resource.loading, resource.data, selected, report, setSelected]);
  useEffect(() => { if (!active) setSelected(null); }, [active, setSelected]);
  return <View style={styles.section}>
    <View style={styles.sectionHeader}>
      <View style={styles.titleRow}><Heading>Shift reports</Heading>{resource.data ? <Pill label={`${reports.length}`} /> : null}</View>
      <CompactAction label="Refresh shift reports" variant="quiet" icon="refresh-outline" loading={resource.loading}
        onPress={() => { void resource.refresh({ preserveData: true }); }} />
    </View>
    {resource.loading && !resource.data ? <Card><Loading label="Getting your team's shift reports…" /></Card> : resource.error ? <Notice message={resource.error} kind="error" />
      : reports.length === 0 ? <Card><EmptyState icon="reader-outline" title="No shift reports" description="New handoffs appear here." /></Card>
      : <View style={styles.list}>
        {reports.slice(0, limit).map(item => <Pressable key={item.id}
          accessibilityRole="button" accessibilityState={{ selected: selected === item.id }}
          accessibilityLabel={`${item.employee}, ${item.shift} shift, ${item.storeName}, ${friendlyDate(item.date)}${item.status === 'ready' ? '' : `, ${item.status}`}`}
          onPress={() => setSelected(item.id)} style={({ pressed }) => [styles.row,
            selected === item.id && styles.selected, pressed && { opacity: 0.65 }]}>
          <View style={layout.flex}><View style={styles.metaRow}><Text style={styles.store}>{item.storeName}</Text>
            {item.status !== 'ready' ? <Text style={styles.status}>{item.status}</Text> : null}</View>
            <Text style={styles.name}>{item.employee}</Text>
            <Text style={styles.meta}>{item.shift} · {friendlyDate(item.date)}</Text></View>
          <Ionicons name="chevron-forward" size={18} color={colors.primary} accessible={false} />
        </Pressable>)}
        {reports.length > limit ? <Button title="Show more shift reports" variant="secondary" onPress={() => setLimit(limit + 30)} /> : null}
      </View>}
    {active && selected ? <Sheet title="Shift report" closeLabel="Close shift report" testID="shift-report-modal" onClose={() => setSelected(null)}>
      {resource.loading && !report ? <Loading label="Opening shift report…" /> : resource.error ? <>
        <Notice message={resource.error} kind="error" />
        <Button title="Retry shift report" variant="secondary" onPress={() => { void resource.refresh(); }} />
      </> : report ? <ShiftReportDetail report={report} /> : null}
    </Sheet> : null}
  </View>;
}

function ShiftReportDetail({ report }: { report: ShiftReport }) {
  return <View style={layout.gap}>
    <Pill label={report.storeName} /><Heading>{report.employee}'s handoff</Heading>
    <Body muted>{report.shift} shift · {friendlyDate(report.date)}</Body>
    <Heading>Original notes</Heading><Body>{report.notes}</Body><View style={layout.divider} />
    {report.status !== 'ready' ? <Pill label={report.status} /> : null}
    {report.status === 'pending' || report.status === 'processing' ? <Notice message="Preparing briefing. Refresh to check again." />
      : report.status === 'failed' ? <Notice kind="error" message="Briefing failed. The original report is still available." />
      : report.briefing ? <>
        <Heading>Shift briefing</Heading><Body>{report.briefing.summary}</Body>
        {report.briefing.wins?.length ? <><Heading>What went well</Heading>{report.briefing.wins.map((win, index) => <Body key={index}>• {win}</Body>)}</> : null}
        {report.briefing.risks?.length ? <><Heading>Needs attention</Heading>{report.briefing.risks.map((risk, index) => <Body key={index}>• {risk}</Body>)}</> : null}
        {report.briefing.follow_up ? <Card style={{ backgroundColor: colors.soft }}><Heading>Next steps</Heading><Body>{report.briefing.follow_up}</Body></Card> : null}
      </> : <Body muted>No briefing is available for this report yet.</Body>}
  </View>;
}

const styles = StyleSheet.create({
  section: { gap: 8 }, list: { gap: 8 },
  sectionHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  titleRow: { flex: 1, minWidth: 0, flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' },
  row: { borderWidth: 1, borderColor: colors.line, backgroundColor: colors.card, borderRadius: 14, padding: 12,
    minHeight: 80, flexDirection: 'row', alignItems: 'center', gap: 8 },
  selected: { backgroundColor: colors.blush, borderColor: colors.primary },
  metaRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' },
  store: { color: colors.muted, fontSize: 12, lineHeight: 18, flexShrink: 1 },
  name: { fontSize: 18, lineHeight: 24, fontWeight: '600', color: colors.ink, marginVertical: 3 },
  meta: { fontSize: 13, lineHeight: 20, color: colors.muted },
  status: { fontSize: 11, lineHeight: 16, fontWeight: '600', color: colors.primary, textTransform: 'capitalize',
    backgroundColor: colors.soft, borderRadius: 8, paddingHorizontal: 7, paddingVertical: 2 },
});
