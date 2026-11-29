import Ionicons from '@expo/vector-icons/Ionicons';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { useSession } from '@/src/session/SessionProvider';
import { useRememberedState } from '@/src/restoration/WorkspaceProvider';
import { productionApi, type ProductionLog } from '@/src/production/api';
import { ProductionForecast, type ForecastAttempts } from '@/src/reports/ProductionForecast';
import { ProductionReportDetail } from '@/src/reports/ProductionReportDetail';
import { Card, EmptyState, Heading, Loading, Notice, Pill, layout } from '@/src/ui/components';
import { CompactAction } from '@/src/ui/CompactAction';
import { Sheet } from '@/src/ui/Sheet';
import { Text } from '@/src/ui/Typography';
import { colors, friendlyDate } from '@/src/ui/theme';
import { Pages, useInventoryResource } from '@/src/inventory/shared';

export interface ProductionReportsProps {
  active?: boolean;
  refreshKey?: number;
}

export function ProductionReports({ active = true }: ProductionReportsProps = {}) {
  const { actor, request, stores } = useSession();
  const api = useMemo(() => productionApi(request), [request]);
  const [cursor, setCursor] = useRememberedState('reports.production.cursor', '');
  const [selected, setSelected] = useRememberedState<string | null>('reports.production.selected', null);
  const [forecastOpen, setForecastOpen] = useState(false);
  const [forecastLogId, setForecastLogId] = useState<string | undefined>();
  const [forecastLocked, setForecastLocked] = useState(false);
  const forecastAttempts = useRef(new Map<string, string>()) as ForecastAttempts;
  const resource = useInventoryResource(useCallback(() => api.logs(cursor), [api, cursor]));
  const selectedSummary = resource.data?.items.find(item => item.id === selected);
  const storeName = stores.find(item => item.storeId === actor?.storeId)?.storeName || 'Current store';
  const canForecast = ['forecasts.view', 'reports.view', 'production.view', 'inventory.view']
    .every(capability => actor?.capabilities.includes(capability));

  useEffect(() => {
    if (!active) {
      setSelected(null);
      setForecastOpen(false);
    }
  }, [active, setSelected]);

  useEffect(() => {
    if (!resource.loading && resource.data && selected && !selectedSummary && !cursor) {
      setSelected(null);
    }
  }, [cursor, resource.data, resource.loading, selected, selectedSummary, setSelected]);

  if (!actor?.capabilities.includes('production.view')) {
    return <Notice message="Your account cannot view production reports for this store." kind="error" />;
  }

  const openDetail = (id: string) => {
    setSelected(id);
  };
  const openForecast = (logId?: string) => {
    setForecastLogId(logId);
    setForecastOpen(true);
  };
  const closeSheet = () => {
    if (forecastOpen) {
      if (!forecastLocked) setForecastOpen(false);
    } else {
      setSelected(null);
    }
  };
  const changePage = (value: string) => {
    setCursor(value);
    setSelected(null);
    setForecastOpen(false);
  };

  return <View style={styles.section}>
    <View style={styles.sectionHeader}>
      <View style={styles.titleRow}>
        <Heading>Production reports</Heading>
        {resource.data ? <Pill label={`${resource.data.items.length}`} /> : null}
      </View>
      <View style={styles.headerActions}>
        {canForecast ? <CompactAction label="Show forecast" title="Forecast" icon="analytics-outline"
          variant="secondary" onPress={() => { setSelected(null); openForecast(); }} /> : null}
        <CompactAction label="Refresh production reports" icon="refresh-outline" variant="quiet"
          loading={resource.loading} onPress={() => { void resource.refresh({ preserveData: true }); }} />
      </View>
    </View>

    {resource.loading && !resource.data ? <Card><Loading label="Opening production reports…" /></Card>
      : resource.error ? <Notice message={resource.error} kind="error" />
      : !resource.data?.items.length ? <Card><EmptyState icon="time-outline" title="No production reports" description="Confirmed production appears here." /></Card>
      : <>
        <View style={styles.list}>
          {resource.data.items.map(item => <ProductionRow key={item.id} item={item} storeName={storeName}
            selected={selected === item.id} onPress={() => openDetail(item.id)} />)}
        </View>
        <Pages next={resource.data.nextCursor} cursor={cursor} setCursor={changePage} />
      </>}

    {active && (selected || forecastOpen) && (!forecastOpen || canForecast) ? <Sheet
      title={forecastOpen ? 'Production forecast' : 'Production report'}
      closeLabel={forecastOpen ? 'Close forecast' : 'Close production report'}
      testID={forecastOpen ? 'production-forecast-modal' : 'production-report-modal'}
      locked={forecastOpen && forecastLocked} onClose={closeSheet}>
      {forecastOpen ? <ProductionForecast key={`${actor.storeId}:${forecastLogId || 'store'}`} logId={forecastLogId}
        attempts={forecastAttempts} onRequestingChange={setForecastLocked} />
        : selected ? <ProductionReportDetail id={selected} canForecast={canForecast}
          onShowForecast={() => openForecast(selected)} /> : null}
    </Sheet> : null}
  </View>;
}

function ProductionRow({ item, storeName, selected, onPress }: {
  item: ProductionLog;
  storeName: string;
  selected: boolean;
  onPress: () => void;
}) {
  const totalBatches = item.entries.reduce((sum, entry) => sum + entry.batches, 0);
  return <Pressable accessibilityRole="button" accessibilityState={{ selected }}
    accessibilityLabel={`${storeName}, ${item.businessDate}, ${item.entries.length} flavors, ${totalBatches} batches, recorded by ${item.createdBy}, ${item.state}`}
    onPress={onPress} style={({ pressed }) => [styles.row, selected && styles.selected, pressed && styles.pressed]}>
    <View style={layout.flex}>
      <View style={styles.rowHeading}>
        <Text style={styles.date}>{item.businessDate}</Text>
        <Text style={styles.status}>{item.state}</Text>
      </View>
      <Text style={styles.name}>{item.entries.length} flavor{item.entries.length === 1 ? '' : 's'} · {totalBatches} batch{totalBatches === 1 ? '' : 'es'}</Text>
      <Text style={styles.meta}>{storeName} · Recorded by {item.createdBy} · {friendlyDate(item.createdAt)}</Text>
    </View>
    <Ionicons name="chevron-forward" size={18} color={colors.primary} accessible={false} />
  </Pressable>;
}

const styles = StyleSheet.create({
  section: { width: '100%', gap: 8 },
  sectionHeader: { width: '100%', flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center',
    justifyContent: 'space-between', gap: 8 },
  titleRow: { flexGrow: 1, flexShrink: 1, minWidth: 0, flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8 },
  headerActions: { flexShrink: 0, flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', justifyContent: 'flex-end', gap: 6 },
  list: { width: '100%', gap: 8 },
  row: { width: '100%', borderWidth: 1, borderColor: colors.line, backgroundColor: colors.card, borderRadius: 14,
    padding: 12, minHeight: 80, flexDirection: 'row', alignItems: 'center', gap: 8 },
  selected: { backgroundColor: colors.blush, borderColor: colors.primary },
  pressed: { opacity: 0.65 },
  rowHeading: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', gap: 10 },
  date: { flexShrink: 1, color: colors.primary, fontSize: 13, lineHeight: 18, fontWeight: '700' },
  status: { flexShrink: 0, color: colors.primary, fontSize: 11, lineHeight: 16, fontWeight: '700', textTransform: 'capitalize' },
  name: { color: colors.ink, fontSize: 15, lineHeight: 21, fontWeight: '700', marginTop: 2 },
  meta: { color: colors.muted, fontSize: 12, lineHeight: 17, marginTop: 2 },
});
