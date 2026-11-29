import React, { useCallback, useEffect } from 'react';
import { Alert, Pressable, StyleSheet, View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { useLocalSearchParams } from 'expo-router';
import { Body, Button, Card, Field, Heading, Loading, Notice, Screen } from '@/src/ui/components';
import { Text } from '@/src/ui/Typography';
import { useTask } from '@/src/ui/useTask';
import { colors, fonts, friendlyDate } from '@/src/ui/theme';
import { useRememberedState } from '@/src/restoration/WorkspaceProvider';
import { usePageBack } from '@/src/navigation/usePageBack';
import { validId } from '../api';
import { InventoryItem, InventoryList } from '../InventoryItem';
import { InventoryPage, LoadError, Pages, useInventoryNavigation, useInventoryResource } from '../shared';
import { useCounts, CountHeading, countBackTo, countRouteParams } from './shared';
import { quantityLabel, weightedQuantityLabel } from './measurements';
import { useOfflineCount } from './OfflineCountsProvider';
import { CountWorkspaceScreen } from './CountWorkspaceScreen';
import { CountOptions } from './CountOptions';
import { CountProductSearch } from './CountProductSearch';

function today() { const date = new Date(); return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`; }
export function CountsScreen() {
  const { returnTo } = useLocalSearchParams<{ returnTo?: string }>();
  return <InventoryPage title="Count inventory." backTo={countBackTo(returnTo)}><CountStart returnTo={returnTo} /></InventoryPage>;
}
function CountStart({ returnTo }: { returnTo?: string }) {
  const { api, identity, canCount, actor } = useCounts(); const task = useTask(); const nav = useInventoryNavigation();
  const [day, setDay, resetDay] = useRememberedState('inventory.count.start-day', today);
  const resource = useInventoryResource(useCallback(() => api.status(), [api]));
  if (resource.loading) return <Loading label="Checking open counts…" />;
  if (resource.error || !resource.data || resource.data.storeId !== actor?.storeId) return <LoadError error={resource.error || 'Count status is unavailable.'} refresh={resource.refresh} />;
  const open = resource.data.openCount;
  return <><Notice message={task.error} kind="error" />
    {open ? <><CountHeading item={open} /><Card><Body>Continue your store’s open count.</Body>
      <Button title={open.state === 'review' ? 'Review open count' : 'Resume count'} onPress={() => nav.open({ pathname: open.state === 'review' ? '/counts/[countId]/review' : '/counts/[countId]', params: { countId: open.id, ...countRouteParams(returnTo) } })} />
    </Card></> : <Card><Heading>Start a fresh store count</Heading><Body>Count every active catalog product, with or without a shelf. Choose “None here” for items you don’t have.</Body>
      <Body muted>Stock updates only when the count is finalized.</Body>
      {canCount ? <><Field label="Count date (YYYY-MM-DD)" value={day} onChangeText={setDay} maxLength={10} editable={!task.pending} autoCorrect={false} />
        <Button title="Start store count" loading={task.pending} disabled={!/^\d{4}-\d{2}-\d{2}$/.test(day)} onPress={() => { void task.run(() => api.start(day, identity), count => { resetDay(); nav.open({ pathname: '/counts/[countId]', params: { countId: count.id, ...countRouteParams(returnTo) } }); }); }} />
      </> : <Body muted>Ask an administrator for permission to enter inventory counts.</Body>}
    </Card>}
    <Button title="Count history" variant="secondary" onPress={() => nav.open({ pathname: '/counts/history', params: countRouteParams(returnTo) })} />
  </>;
}
export function CountSessionScreen() {
  const { countId, returnTo } = useLocalSearchParams<{ countId: string; returnTo?: string }>();
  if (validId(countId)) return <CountWorkspaceScreen id={countId} returnTo={returnTo} />;
  return <InventoryPage title="Count" backTo={{ pathname: '/counts', params: countRouteParams(returnTo) }}><Notice message="This count is unavailable." kind="error" /></InventoryPage>;
}
export function CountReviewScreen() {
  const { countId, returnTo } = useLocalSearchParams<{ countId: string; returnTo?: string }>();
  return validId(countId) ? <CountReview id={countId} returnTo={returnTo} />
    : <InventoryPage title="Review count" backTo={countBackTo(returnTo)}><Notice message="This count is unavailable." kind="error" /></InventoryPage>;
}
function CountReview({ id, returnTo }: { id: string; returnTo?: string }) {
  const { api, identity, canCount, canApprove, actor, stores } = useCounts(); const nav = useInventoryNavigation(); const task = useTask();
  const queue = useOfflineCount();
  const [filters, setFilters] = useRememberedState(`inventory.count.${id}.review`, { query: '', cursor: '' });
  const [searchValue, setSearchValue] = useRememberedState(`inventory.count.${id}.review.search.input`, () => filters.query);
  const search = useCallback((query: string) => {
    setFilters(value => ({ ...value, query, cursor: '' }));
  }, [setFilters]);
  useEffect(() => {
    if (searchValue.trim() === filters.query) return;
    const timer = setTimeout(() => search(searchValue.trim()), 250);
    return () => clearTimeout(timer);
  }, [searchValue, filters.query, search]);
  const { query, cursor } = filters; const setCursor = (cursor: string) => setFilters(value => ({ ...value, cursor }));
  const resource = useInventoryResource(useCallback(() => api.detail(id), [api, id]));
  const comparisons = useInventoryResource(useCallback(() => api.comparison(id, query, cursor), [api, id, query, cursor]));
  const entriesHref = { pathname: '/counts/[countId]', params: { countId: id, ...countRouteParams(returnTo) } } as const;
  const parent = nav.parent(entriesHref);
  const parentPath = typeof parent.href === 'string' ? parent.href : parent.href.pathname;
  const back = () => nav.back(entriesHref);
  usePageBack(back, !task.pending);
  const storeName = stores.find(store => store.storeId === actor?.storeId)?.storeName || 'Current store';
  const shell = (children: React.ReactNode, action?: React.ReactNode, date?: string) => <Screen title="Review count" compact header={<View style={reviewStyles.header}>
    <View style={reviewStyles.headerTop}>
      <Pressable accessibilityRole="button" accessibilityLabel={parent.label} disabled={task.pending} onPress={back}
        style={({ pressed }) => [reviewStyles.back, pressed && reviewStyles.pressed, task.pending && reviewStyles.disabled]}>
        <Ionicons name="arrow-back" size={20} color={colors.primary} />
        <Text style={reviewStyles.backLabel}>Back</Text>
      </Pressable>
      <View style={reviewStyles.headerActions}>
        <CountOptions countId={id} returnTo={returnTo} compact />
        {action}
      </View>
    </View>
    <Text accessibilityRole="header" style={reviewStyles.title}>Review count</Text>
    <Text style={reviewStyles.muted}>{storeName}{date ? ` · ${date}` : ''}</Text>
  </View>}>{children}</Screen>;
  if (!actor?.capabilities.includes('inventory.view')) return shell(<Notice message="Your account does not have access to this count." kind="error" />);
  if (resource.loading) return shell(<Loading label="Loading count review…" />);
  if (resource.error || !resource.data || resource.data.storeId !== actor.storeId) return shell(<LoadError error={resource.error || 'Count unavailable.'} refresh={resource.refresh} />);
  const count = resource.data, complete = count.totalLines > 0 && count.countedLines === count.totalLines;
  const queueChecking = queue.status === 'loading' || queue.status === 'idle';
  const queueBlocked = !!queue.error || queue.pendingLineIds.length > 0 || queue.syncing
    || !!(queue.count?.id === id && (queue.count.totalLines > queue.lines.length || queue.count.catalogProductsAvailable || queue.count.catalogRefreshAvailable));
  const act = (action: 'review' | 'post' | 'reopen' | 'cancel') => { void task.run(() => api.transition(count, action, identity), () => {
    if (action === 'reopen') {
      if (parentPath === `/counts/${id}`) nav.back(entriesHref); else nav.open(entriesHref);
    } else { void resource.refresh(); void comparisons.refresh(); }
  }); };
  const transitionDisabled = task.pending || queueChecking || queueBlocked || !complete || !!count.configurationChanged;
  const headerAction = count.state === 'draft' && canCount
    ? <ReviewHeaderAction title="Submit" accessibilityLabel="Submit for review" loading={task.pending} disabled={transitionDisabled} onPress={() => act('review')} />
    : count.state === 'review' && canApprove
      ? <ReviewHeaderAction title="Finalize" accessibilityLabel="Finalize inventory count" loading={task.pending} disabled={transitionDisabled}
        onPress={() => Alert.alert('Finalize this count?', 'This replaces the counted products’ current stock with these reviewed totals and saves permanent history.', [{ text: 'Keep reviewing', style: 'cancel' }, { text: 'Finalize count', onPress: () => act('post') }])} />
      : null;
  if (queueChecking) return shell(<Loading label="Checking saved entries…" />, headerAction, count.businessDate);
  if (queueBlocked) return shell(<><Notice message="Sync or resolve your saved entries before reviewing this count." />
    <Button title="Return to count" onPress={() => nav.open({ pathname: '/counts/[countId]', params: { countId: queue.count?.id || id, ...countRouteParams(returnTo) } })} />
  </>, headerAction, count.businessDate);
  return shell(<><View style={reviewStyles.summary}>
      <Text style={reviewStyles.summaryStrong}>{count.countedProducts}/{count.totalProducts} products counted</Text>
      <Text style={reviewStyles.muted}>{count.state === 'draft' ? 'Counting in progress' : count.state === 'review' ? 'Awaiting approval' : count.state === 'posted' ? 'Finalized' : 'Cancelled'} · Started by @{count.startedBy}</Text>
      {count.postedBy ? <Text style={reviewStyles.muted}>Finalized by @{count.postedBy}</Text> : null}
    </View>
    <Notice message={task.error} kind="error" />
    {count.configurationChanged ? <Notice message={count.catalogProductsAvailable || count.catalogRefreshAvailable
      ? 'Catalog changes will be applied after saved entries finish syncing.'
      : 'Products or shelves changed incompatibly during this count. Use count options to cancel it.'} kind="error" /> : null}
    {parentPath !== `/counts/${id}` ? <Button title="View count entries" variant="quiet" disabled={task.pending} onPress={() => nav.open(entriesHref)} /> : null}
    {count.state === 'review' && canApprove ? <Button title="Return to counting" variant="secondary" disabled={task.pending} onPress={() => act('reopen')} /> : null}
      {count.state === 'review' && !canApprove ? <Body muted>An account with count-approval permission must finalize this count.</Body> : null}
      {count.state === 'posted' ? <><Notice message="Count finalized. Current inventory now shows these totals." /><Button title="View current inventory" onPress={() => nav.open('/stock')} /></> : null}
    <CountProductSearch value={searchValue} onChange={setSearchValue} onSubmit={() => search(searchValue.trim())}
      onClear={() => { setSearchValue(''); search(''); }} />
    {comparisons.loading ? <Loading label="Comparing quantities…" /> : comparisons.error || !comparisons.data ? <LoadError {...comparisons} /> : <>
      {!comparisons.data.items.length ? <View style={reviewStyles.empty}><Body>No matching products.</Body></View> : null}
      <View>{comparisons.data.items.map(item => <View key={item.productId} style={reviewStyles.row}>
        <View style={reviewStyles.rowHeading}>
          <View style={reviewStyles.product}>
            <Text style={reviewStyles.productName}>{item.name}</Text>
            {item.locations > 1 ? <Text style={reviewStyles.muted}>{item.locations} {count.workflow === 'back_front' ? 'count' : 'shelf'} entries</Text> : null}
          </View>
          <View style={reviewStyles.amount}>
            <Text style={reviewStyles.quantity}>{item.quantity === null ? 'Not complete' : weightedQuantityLabel(item.quantity, item.quantityKg, item)}</Text>
            {item.weightPerEachKg && item.quantity !== null ? <Text style={reviewStyles.muted}>≈ {quantityLabel(item.quantity, 'each')}</Text> : null}
          </View>
        </View>
        <Text style={reviewStyles.detail}>{count.workflow === 'back_front'
          ? `Back: ${item.backQuantity === null ? 'Not complete' : weightedQuantityLabel(item.backQuantity, item.backQuantityKg, item)} + Front: ${item.frontQuantity === null ? 'Not complete' : weightedQuantityLabel(item.frontQuantity, item.frontQuantityKg, item)}`
          : `Previous: ${item.previousQuantity === null ? 'No previous count' : weightedQuantityLabel(item.previousQuantity, item.previousQuantityKg, item)}`}</Text>
        <Text style={reviewStyles.detail}>{item.missing ? `${item.missing} entries still need a count` : item.previousQuantity === null ? 'Opening balance' : `Change: ${item.difference && !item.difference.startsWith('-') && item.difference !== '0' ? '+' : ''}${item.weightPerEachKg ? quantityLabel(item.differenceKg ?? null, 'kg') : quantityLabel(item.difference, item.baseUnit)}`}</Text>
      </View>)}</View><Pages next={comparisons.data.nextCursor} cursor={cursor} setCursor={setCursor} />
    </>}
  </>, headerAction, count.businessDate);
}

function ReviewHeaderAction({ title, accessibilityLabel, loading, disabled, onPress }: {
  title: string; accessibilityLabel: string; loading: boolean; disabled: boolean; onPress: () => void;
}) {
  return <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel}
    accessibilityState={{ disabled: disabled || loading, busy: loading }} disabled={disabled || loading} onPress={onPress}
    style={({ pressed }) => [reviewStyles.action, (disabled || loading) && reviewStyles.disabled, pressed && reviewStyles.pressed]}>
    <Text style={reviewStyles.actionText}>{loading ? 'Working…' : title}</Text>
  </Pressable>;
}

const reviewStyles = StyleSheet.create({
  header: { gap: 4, marginBottom: 4 },
  headerTop: { minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  headerActions: { flexDirection: 'row', alignItems: 'center', justifyContent: 'flex-end', gap: 4 },
  back: { minHeight: 44, flexDirection: 'row', alignItems: 'center', gap: 6, paddingRight: 8 },
  backLabel: { color: colors.primary, fontSize: 15 },
  title: { color: colors.ink, fontSize: 36, fontWeight: '500', fontFamily: fonts.display, marginVertical: 4 },
  muted: { color: colors.muted, fontSize: 13 },
  summary: { gap: 3, paddingBottom: 4 }, summaryStrong: { color: colors.ink, fontSize: 15, fontWeight: '600' },
  action: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 12, borderRadius: 12, backgroundColor: colors.primary },
  actionText: { color: colors.onPrimary, fontSize: 14, fontWeight: '600' },
  row: { minHeight: 72, gap: 5, borderBottomWidth: 1, borderBottomColor: colors.line, paddingVertical: 12, paddingHorizontal: 2 },
  rowHeading: { flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  product: { flex: 1, minWidth: 0, gap: 3 }, productName: { color: colors.ink, fontSize: 15, fontWeight: '600' },
  amount: { maxWidth: '46%', flexShrink: 0, alignItems: 'flex-end', gap: 2 },
  quantity: { color: colors.ink, fontSize: 14, fontWeight: '600', textAlign: 'right', fontVariant: ['tabular-nums'] },
  detail: { color: colors.muted, fontSize: 13, lineHeight: 18 },
  empty: { paddingVertical: 24 }, disabled: { opacity: 0.55 }, pressed: { opacity: 0.72 },
});
export function CountHistoryScreen() {
  const { returnTo } = useLocalSearchParams<{ returnTo?: string }>();
  return <InventoryPage title="Count history." backTo={returnTo === 'stock' ? '/stock' : '/counts'}><History returnTo={returnTo} /></InventoryPage>;
}
function History({ returnTo }: { returnTo?: string }) {
  const { api } = useCounts(); const nav = useInventoryNavigation(); const [cursor, setCursor] = useRememberedState('inventory.count.history.cursor', '');
  const resource = useInventoryResource(useCallback(() => api.history(cursor), [api, cursor]));
  if (resource.loading) return <Loading label="Loading count history…" />;
  if (resource.error || !resource.data) return <LoadError {...resource} />;
  return <><Card><Heading>A record of every completed count</Heading><Body>Finalized and cancelled counts.</Body></Card>
    {!resource.data.items.length ? <Card><Body>No completed counts yet.</Body></Card> : null}
    <InventoryList>{resource.data.items.map(item => <InventoryItem key={item.id}
      title={item.businessDate}
      subtitle={`${item.totalProducts} products · Started by @${item.startedBy}`}
      detail={friendlyDate(item.startedAt)}
      status={item.state === 'posted' ? 'Finalized' : 'Cancelled'}
      label={`Open count ${item.businessDate}`}
      onPress={() => nav.open({ pathname: '/counts/[countId]/review', params: { countId: item.id, ...countRouteParams(returnTo) } })}
    />)}</InventoryList><Pages next={resource.data.nextCursor} cursor={cursor} setCursor={setCursor} />
  </>;
}
