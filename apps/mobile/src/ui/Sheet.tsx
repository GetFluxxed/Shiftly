import React, { useRef } from 'react';
import { AccessibilityInfo, findNodeHandle, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView,
  StyleSheet, View, useWindowDimensions } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { usePageBack } from '../navigation/usePageBack';
import { Heading } from './components';
import { colors } from './theme';

/** Mount only while open; uses the same safe-area sheet layout as inventory. */
export function Sheet({ title, closeLabel, onClose, locked = false, children, footer, testID }: React.PropsWithChildren<{
  title: string; closeLabel: string; onClose: () => void; locked?: boolean; footer?: React.ReactNode; testID?: string;
}>) {
  const { width, height } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const heading = useRef<React.ComponentRef<typeof View>>(null);
  const phone = width < 700;
  const close = () => { if (!locked) onClose(); };
  usePageBack(close);
  const focusHeading = () => {
    if (Platform.OS === 'web') return;
    const node = findNodeHandle(heading.current);
    if (node) AccessibilityInfo.setAccessibilityFocus(node);
  };
  return <Modal visible transparent animationType={phone ? 'slide' : 'fade'} statusBarTranslucent
    onRequestClose={close} onShow={focusHeading} accessibilityViewIsModal>
    <View style={[styles.layer, phone ? styles.phoneLayer : styles.wideLayer]}>
      <View style={styles.backdrop} />
      <KeyboardAvoidingView testID={testID} accessibilityLabel={title} accessibilityViewIsModal
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        style={[styles.dialog, phone
          ? [styles.sheet, { maxHeight: Math.max(0, height - insets.top - 12), paddingBottom: insets.bottom }]
          : [styles.centered, { maxHeight: Math.max(0, height - insets.top - insets.bottom - 48) }]]}>
        <View style={styles.header}>
          <View ref={heading} style={styles.heading} accessible={Platform.OS !== 'web'}
            accessibilityRole={Platform.OS === 'web' ? undefined : 'header'} accessibilityLabel={Platform.OS === 'web' ? undefined : title}>
            <Heading>{title}</Heading>
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel={closeLabel} disabled={locked}
            accessibilityState={{ disabled: locked }} onPress={close} style={({ pressed }) => [styles.close, pressed && styles.pressed]}>
            <Ionicons name="close" size={24} color={locked ? colors.muted : colors.primary} accessible={false} />
          </Pressable>
        </View>
        <ScrollView style={styles.scroll} contentContainerStyle={styles.content}
          keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">{children}</ScrollView>
        {footer ? <View style={styles.footer}>{footer}</View> : null}
      </KeyboardAvoidingView>
    </View>
  </Modal>;
}

const styles = StyleSheet.create({
  layer: { flex: 1 }, phoneLayer: { justifyContent: 'flex-end' },
  wideLayer: { justifyContent: 'center', alignItems: 'center', padding: 24 },
  backdrop: { position: 'absolute', inset: 0, backgroundColor: 'rgba(45,28,18,0.42)' },
  dialog: { width: '100%', backgroundColor: colors.paper, borderWidth: 1, borderColor: colors.line, overflow: 'hidden' },
  sheet: { borderTopLeftRadius: 24, borderTopRightRadius: 24 }, centered: { maxWidth: 680, borderRadius: 24 },
  header: { minHeight: 64, paddingLeft: 18, paddingRight: 8, paddingVertical: 8, backgroundColor: colors.card,
    borderBottomWidth: 1, borderBottomColor: colors.line, flexDirection: 'row', alignItems: 'center', gap: 8 },
  heading: { flex: 1, minWidth: 0 },
  close: { width: 48, height: 48, borderRadius: 24, alignItems: 'center', justifyContent: 'center', flexShrink: 0 },
  pressed: { backgroundColor: colors.blush },
  scroll: { flexShrink: 1 }, content: { padding: 18, gap: 14 },
  footer: { padding: 18, backgroundColor: colors.card, borderTopWidth: 1, borderTopColor: colors.line },
});
