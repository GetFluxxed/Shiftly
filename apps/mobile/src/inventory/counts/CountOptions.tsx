import React, { useEffect, useState } from 'react';
import { Alert, Modal, Pressable, StyleSheet, View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { Body, Button, Heading, Notice } from '@/src/ui/components';
import { Text } from '@/src/ui/Typography';
import { colors } from '@/src/ui/theme';
import { useInventoryNavigation } from '../shared';
import { countRouteParams, type CountReturnTo, useCounts } from './shared';
import { useOfflineCount } from './OfflineCountsProvider';

export function CountOptions({ countId, returnTo, compact = false }: { countId: string; returnTo?: CountReturnTo; compact?: boolean }) {
  const { actor, canApprove } = useCounts();
  const queue = useOfflineCount();
  const nav = useInventoryNavigation();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const count = queue.count?.id === countId ? queue.count : null;
  const busy = queue.cancelling || queue.adopting;
  useEffect(() => {
    if (!open || queue.count?.id === countId || queue.cancelling) return;
    setError(null);
    void queue.controller.open(countId).catch(failure => setError(failure instanceof Error ? failure.message : 'This count could not be prepared.'));
  }, [countId, open, queue.cancelling, queue.controller, queue.count?.id]);
  const cancel = () => Alert.alert('Cancel this count?', 'Saved entries will stay in count history. Current inventory will not change.', [
    { text: 'Keep counting', style: 'cancel' },
    { text: 'Cancel count', style: 'destructive', onPress: () => { setError(null); void queue.controller.cancel().then(() => {
      setOpen(false); nav.open({ pathname: '/counts', params: countRouteParams(returnTo) });
    }).catch(failure => setError(failure instanceof Error ? failure.message : 'This count could not be cancelled.')); } },
  ]);
  return <>
    {compact ? <Pressable accessibilityRole="button" accessibilityLabel="Count options" onPress={() => setOpen(true)} style={styles.icon}>
      <Ionicons name="ellipsis-horizontal" size={22} color={colors.primary} />
    </Pressable> : <Button title="Count options" variant="quiet" onPress={() => setOpen(true)} />}
    <Modal visible={open} transparent animationType="fade" onRequestClose={() => { if (!busy) setOpen(false); }} accessibilityViewIsModal>
      <View style={styles.layer}><Pressable accessibilityRole="button" accessibilityLabel="Close count options" disabled={busy} onPress={() => setOpen(false)} style={styles.backdrop} />
        <View style={styles.dialog}><View style={styles.heading}><Heading>Count options</Heading><Pressable accessibilityRole="button" accessibilityLabel="Close count options" disabled={busy} onPress={() => setOpen(false)} style={styles.icon}>
          <Ionicons name="close" size={23} color={colors.primary} />
        </Pressable></View>
          <Notice message={error} kind="error" />
          {actor?.capabilities.includes('catalog.manage') ? <Button title="Add product" variant="secondary" disabled={busy || queue.syncing} onPress={() => { setOpen(false); nav.open('/catalog/new'); }} /> : null}
          {count && ['draft', 'review'].includes(count.state) && canApprove ? <Button title="Cancel count" variant="danger" loading={queue.cancelling} disabled={busy && !queue.cancelling} onPress={cancel} /> : null}
          {!actor?.capabilities.includes('catalog.manage') && !canApprove ? <Body muted>No count options are available for this account.</Body> : null}
          {queue.cancelling ? <Text style={styles.status}>Syncing saved entries before cancellation…</Text> : null}
        </View>
      </View>
    </Modal>
  </>;
}

const styles = StyleSheet.create({
  icon: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  layer: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 24 },
  backdrop: { position: 'absolute', inset: 0, backgroundColor: 'rgba(45,28,18,0.42)' },
  dialog: { width: '100%', maxWidth: 480, padding: 18, gap: 12, borderRadius: 20, backgroundColor: colors.paper, borderWidth: 1, borderColor: colors.line },
  heading: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
  status: { color: colors.muted, fontSize: 13 },
});
