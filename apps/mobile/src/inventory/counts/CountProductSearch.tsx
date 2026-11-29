import React from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { useFontsReady } from '@/src/ui/Typography';
import { colors, fonts } from '@/src/ui/theme';

export function CountProductSearch({ value, onChange, onSubmit, onClear }: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onClear: () => void;
}) {
  const fontsReady = useFontsReady();
  return <View style={styles.search}>
    <Ionicons name="search-outline" size={20} color={colors.muted} accessible={false} />
    <TextInput accessibilityLabel="Find a product" placeholder="Find a product" placeholderTextColor={colors.muted}
      selectionColor={colors.accentStrong} value={value} maxLength={160} autoCorrect={false} returnKeyType="search"
      onChangeText={onChange} onSubmitEditing={onSubmit}
      style={[styles.input, { fontFamily: fontsReady ? fonts.body : undefined }]} />
    {value ? <Pressable accessibilityRole="button" accessibilityLabel="Clear product search"
      onPress={onClear} style={styles.clear}>
      <Ionicons name="close-circle-outline" size={20} color={colors.muted} />
    </Pressable> : null}
  </View>;
}

const styles = StyleSheet.create({
  search: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingLeft: 12, borderWidth: 1, borderColor: colors.controlLine, backgroundColor: colors.card, borderRadius: 12 },
  input: { flex: 1, minWidth: 0, minHeight: 46, fontSize: 16, color: colors.ink, paddingVertical: 10, paddingRight: 12 },
  clear: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
});
