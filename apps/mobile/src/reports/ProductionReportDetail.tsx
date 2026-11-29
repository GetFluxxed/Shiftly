import React, { useCallback, useMemo } from 'react';
import { StyleSheet, View } from 'react-native';
import { productionApi } from '@/src/production/api';
import { useSession } from '@/src/session/SessionProvider';
import { Body, Heading, Loading, Notice, Pill, layout } from '@/src/ui/components';
import { CompactAction } from '@/src/ui/CompactAction';
import { Text } from '@/src/ui/Typography';
import { colors, friendlyDate } from '@/src/ui/theme';
import { LoadError, useInventoryResource } from '@/src/inventory/shared';

export function ProductionReportDetail({ id, canForecast, onShowForecast }: {
  id: string;
  canForecast: boolean;
  onShowForecast: () => void;
}) {
  const { request } = useSession();
  const api = useMemo(() => productionApi(request), [request]);
  const resource = useInventoryResource(useCallback(() => api.log(id), [api, id]));

  if (resource.loading) return <Loading label="Opening production report…" />;
  if (resource.error || !resource.data) return <LoadError {...resource} />;

  const item = resource.data;
  return <View style={styles.content}>
    <View style={styles.summary}>
      <View style={layout.flex}>
        <Text accessibilityRole="header" style={styles.date}>{item.businessDate}</Text>
        <Body muted>Recorded by {item.createdBy} · {friendlyDate(item.createdAt)}</Body>
      </View>
      <Pill label={item.state} />
    </View>
    {canForecast ? <View style={styles.action}>
      <CompactAction label="Show forecast" title="Forecast" icon="analytics-outline" variant="secondary" onPress={onShowForecast} />
    </View> : null}
    {item.reversalReason ? <Notice message={`Reversal reason: ${item.reversalReason}`} kind="error" /> : null}

    <View style={styles.section}>
      <Heading>Flavors and batches</Heading>
      {item.entries.map((entry, index) => <View key={`${entry.recipeId}:${entry.revisionId}:${index}`} style={styles.detailRow}>
        <View style={layout.flex}>
          <Text style={styles.detailName}>{entry.name}</Text>
          <Body muted>Recipe yield {entry.yieldAmount} {entry.yieldUnit}</Body>
        </View>
        <Pill label={`${entry.batches} batch${entry.batches === 1 ? '' : 'es'}`} />
      </View>)}
    </View>

    <View style={styles.section}>
      <Heading>Ingredient deductions</Heading>
      {item.ingredients.map(ingredient => <View key={ingredient.productId} style={styles.detailRow}>
        <View style={layout.flex}>
          <Text style={styles.detailName}>{ingredient.name}</Text>
          <Body muted>Recipe {ingredient.recipeAmount} + 1% allowance {ingredient.allowanceAmount} {ingredient.baseUnit}</Body>
        </View>
        <Text style={styles.quantity}>{ingredient.quantity} {ingredient.baseUnit}</Text>
      </View>)}
    </View>
  </View>;
}

const styles = StyleSheet.create({
  content: { width: '100%', gap: 18 },
  summary: { width: '100%', flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  action: { width: '100%', alignItems: 'flex-start' },
  date: { color: colors.ink, fontSize: 22, lineHeight: 28, fontWeight: '700', marginBottom: 3 },
  section: { width: '100%', gap: 10 },
  detailRow: { width: '100%', borderTopWidth: 1, borderTopColor: colors.line, paddingVertical: 12,
    flexDirection: 'row', alignItems: 'center', gap: 12 },
  detailName: { color: colors.ink, fontSize: 16, lineHeight: 22, fontWeight: '700' },
  quantity: { color: colors.ink, fontSize: 14, lineHeight: 20, fontWeight: '700', textAlign: 'right' },
});
