import React from 'react';
import { ActivityIndicator, Pressable, StyleSheet } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { Text } from './Typography';
import { colors } from './theme';

/** Small toolbar actions keep a full touch target and an explicit spoken label. */
export function CompactAction({ label, title, icon, onPress, variant = 'secondary', loading = false, disabled = false }: {
  label: string; title?: string; icon: React.ComponentProps<typeof Ionicons>['name']; onPress: () => void;
  variant?: 'primary' | 'secondary' | 'quiet'; loading?: boolean; disabled?: boolean;
}) {
  const locked = disabled || loading;
  const foreground = variant === 'primary' ? colors.onPrimary : colors.primary;
  return <Pressable accessibilityRole="button" accessibilityLabel={label}
    accessibilityState={{ disabled: locked, busy: loading }} disabled={locked} onPress={onPress}
    style={({ pressed }) => [styles.action, styles[variant], locked && styles.disabled, pressed && styles.pressed]}>
    {loading ? <ActivityIndicator size="small" color={foreground} />
      : <Ionicons name={icon} size={20} color={foreground} accessible={false} />}
    {title ? <Text style={[styles.title, { color: foreground }]}>{title}</Text> : null}
  </Pressable>;
}

const styles = StyleSheet.create({
  action: { minWidth: 44, minHeight: 44, maxWidth: '100%', paddingHorizontal: 12, paddingVertical: 10, borderRadius: 12,
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 7, flexShrink: 0 },
  primary: { backgroundColor: colors.primary },
  secondary: { backgroundColor: colors.soft, borderColor: colors.controlLine, borderWidth: 1 },
  quiet: { backgroundColor: 'transparent' },
  title: { fontSize: 14, lineHeight: 20, fontWeight: '600', flexShrink: 1 },
  disabled: { opacity: 0.55 }, pressed: { opacity: 0.7 },
});
