import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Modal, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { Body, Button, Heading, Loading, Notice } from '@/src/ui/components';
import { colors } from '@/src/ui/theme';
import { useTask } from '@/src/ui/useTask';
import { MutationIdentity } from '../api';
import { stockResetUncertainMessage, type countsApi, type StockResetPreview, type StockResetResult } from './api';

type CountsApi = ReturnType<typeof countsApi>;

export function StockResetModal({ open, storeId, storeName, api, onClose, onReset }: {
  open: boolean; storeId: number; storeName: string; api: CountsApi; onClose: () => void; onReset: (result: StockResetResult) => void;
}) {
  const [preview, setPreview] = useState<StockResetPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [previewRevision, setPreviewRevision] = useState(0);
  const identity = useRef(new MutationIdentity());
  const task = useTask();

  useEffect(() => {
    if (open) identity.current = new MutationIdentity();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let current = true;
    setLoadingPreview(true); setPreview(null); setPreviewError(null); task.setError(null);
    void api.resetPreview().then(value => { if (current) setPreview(value); }).catch(error => {
      if (current) setPreviewError(error instanceof Error ? error.message : 'Unable to load the reset preview.');
    }).finally(() => { if (current) setLoadingPreview(false); });
    return () => { current = false; };
  }, [api, open, previewRevision, task.setError]);

  const reload = useCallback(() => {
    if (task.pending) return;
    identity.current = new MutationIdentity();
    setPreviewRevision(value => value + 1);
  }, [task.pending]);
  const close = () => { if (!task.pending) onClose(); };
  const wrongStore = !!preview && preview.storeId !== storeId;
  const blocked = !preview || wrongStore || preview.productCount === 0 || !!preview.openCountId;
  const uncertain = task.error === stockResetUncertainMessage;
  const confirm = () => {
    if (!preview || blocked) return;
    void task.run(() => api.resetStock(preview, identity.current), onReset);
  };

  return <Modal visible={open} transparent animationType="fade" onRequestClose={close} accessibilityViewIsModal>
    <View style={styles.layer}><View testID="stock-reset-modal" style={styles.dialog}>
      <View style={styles.header}><View style={styles.title}><Heading>Reset current inventory</Heading></View>
        <Pressable accessibilityRole="button" accessibilityLabel="Close inventory reset" disabled={task.pending} onPress={close} style={styles.close}>
          <Ionicons name="close" size={24} color={colors.primary} />
        </Pressable>
      </View>
      <ScrollView contentContainerStyle={styles.content}>
        <Body muted>Temporary testing tool</Body>
        <Body>This will reset current quantities for every product at {storeName}, including products hidden by the current search or shelf filter.</Body>
        <Body muted>Products, packages, containers, shelf assignments, and inventory history will be preserved. Products that have never been counted will remain uncounted.</Body>
        <Notice message="Production entries recorded before this reset cannot be reversed afterward." />
        {loadingPreview ? <Loading label="Checking current inventory…" /> : null}
        <Notice message={previewError || task.error} kind="error" />
        {wrongStore ? <Notice message="The selected store changed while this preview was loading. Close this reset and try again." kind="error" /> : null}
        {preview ? <View style={styles.summary}>
          <Heading>{preview.productCount} {preview.productCount === 1 ? 'product' : 'products'} affected</Heading>
          <Body>{preview.nonzeroProducts} currently have a nonzero quantity.</Body>
          {preview.openCountId ? <Notice message="A physical count is in progress. Finish or cancel that count before resetting inventory." kind="error" /> : null}
          {preview.productCount === 0 ? <Body muted>There are no current product quantities to reset.</Body> : null}
        </View> : null}
        {uncertain && task.error && preview ? <Button title="Retry unchanged reset" variant="danger" disabled={blocked} loading={task.pending} onPress={confirm} /> :
          <Button title="Reset quantities to zero" variant="danger" disabled={blocked || !!task.error} loading={task.pending} onPress={confirm} />}
        {(previewError || task.error) ? <Button title="Reload reset preview" variant="secondary" disabled={task.pending || loadingPreview} onPress={reload} /> : null}
        <Button title="Cancel" variant="quiet" disabled={task.pending} onPress={close} />
      </ScrollView>
    </View></View>
  </Modal>;
}

const styles = StyleSheet.create({
  layer: { flex: 1, backgroundColor: 'rgba(45,28,18,0.42)', justifyContent: 'center', alignItems: 'center', padding: 24 },
  dialog: { width: '100%', maxWidth: 560, maxHeight: '88%', backgroundColor: colors.paper, borderRadius: 24, overflow: 'hidden' },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, padding: 16, borderBottomWidth: 1, borderColor: colors.line },
  title: { flex: 1, minWidth: 0 },
  close: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  content: { padding: 20, gap: 16 },
  summary: { gap: 10, padding: 16, borderRadius: 16, backgroundColor: colors.soft, borderWidth: 1, borderColor: colors.line },
});
