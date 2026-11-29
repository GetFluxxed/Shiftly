import React, { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { useAppNavigation } from '@/src/navigation/useAppNavigation';
import { allowedChecklistRole } from '@/src/checklists/api';
import { ChecklistReports } from '@/src/reports/ChecklistReports';
import { ReportComposer } from '@/src/reports/ReportComposer';
import { ShiftReports } from '@/src/reports/ShiftReports';
import { ProductionReports } from '@/src/reports/ProductionReports';
import { useRememberedState } from '@/src/restoration/WorkspaceProvider';
import { useSession } from '@/src/session/SessionProvider';
import { CompactAction } from '@/src/ui/CompactAction';
import { Notice, Screen } from '@/src/ui/components';
import { Text } from '@/src/ui/Typography';
import { colors } from '@/src/ui/theme';

type Inbox = 'shift' | 'production' | 'checklists';

export function ReportsScreen() {
  const { actor, stores } = useSession();
  const nav = useAppNavigation();
  const canRead = Boolean(actor?.capabilities.includes('reports.view'));
  const canSubmit = Boolean(actor?.capabilities.includes('reports.submit'));
  const canReadProduction = canRead && Boolean(actor?.capabilities.includes('production.view'));
  const canReadChecklists = canRead && allowedChecklistRole(actor?.role);
  const [rememberedWriting, setWriting] = useRememberedState('reports.writing', !canRead);
  const [inbox, setInbox] = useRememberedState<Inbox>('reports.inbox', 'shift');
  const [shiftRevision, setShiftRevision] = useState(0);
  const writing = canSubmit && (!canRead || rememberedWriting);
  const activeInbox = inbox === 'production' && canReadProduction ? 'production'
    : inbox === 'checklists' && canReadChecklists ? 'checklists' : 'shift';
  const store = stores.find(item => item.storeId === actor?.storeId);
  const parent = nav.parent('/today');
  const closeWriter = () => {
    if (canRead) setWriting(false);
    else nav.back('/today');
  };

  if (!canRead && !canSubmit) {
    return <Screen title="Reports" compact>
      <Notice message="Your account does not have reporting access for this store." />
    </Screen>;
  }

  return <Screen
    title="Reports"
    compact
    subtitle={store?.storeName || 'Current store'}
    trailing={canRead && canSubmit ? <CompactAction
      label="Write a report"
      title="Write"
      icon="create-outline"
      variant="primary"
      onPress={() => setWriting(true)}
    /> : undefined}
  >
    {canRead ? <>
      <View accessibilityRole="radiogroup" accessibilityLabel="Report type" style={styles.reportTypes}>
        <ReportTypeOption label="Shift" accessibilityLabel="Shift reports" selected={activeInbox === 'shift'} onPress={() => setInbox('shift')} />
        {canReadProduction ? <ReportTypeOption label="Production" accessibilityLabel="Production reports"
          selected={activeInbox === 'production'} onPress={() => setInbox('production')} /> : null}
        {canReadChecklists ? <ReportTypeOption label="Checklists" accessibilityLabel="Checklist reports"
          selected={activeInbox === 'checklists'} onPress={() => setInbox('checklists')} /> : null}
      </View>
      {activeInbox === 'production'
        ? <ProductionReports active={!writing} />
        : activeInbox === 'checklists' ? <ChecklistReports active={!writing} />
          : <ShiftReports active={!writing} refreshKey={shiftRevision} />}
    </> : null}
    {writing ? <ReportComposer
      onClose={closeWriter}
      onSent={() => setShiftRevision(value => value + 1)}
      returnLabel={canRead ? 'Return to reports' : parent.label}
    /> : null}
  </Screen>;
}

function ReportTypeOption({ label, accessibilityLabel, selected, onPress }: {
  label: string;
  accessibilityLabel: string;
  selected: boolean;
  onPress: () => void;
}) {
  return <Pressable accessibilityRole="radio" accessibilityLabel={accessibilityLabel}
    accessibilityState={{ checked: selected }} aria-checked={selected} onPress={onPress}
    style={({ pressed }) => [styles.reportType, selected && styles.reportTypeSelected, pressed && styles.pressed]}>
    <Text style={[styles.reportTypeText, selected && styles.reportTypeTextSelected]}>{label}</Text>
  </Pressable>;
}

const styles = StyleSheet.create({
  reportTypes: { alignSelf: 'flex-start', flexDirection: 'row', flexWrap: 'wrap', maxWidth: '100%', gap: 4, padding: 4, borderWidth: 1,
    borderColor: colors.line, borderRadius: 25, backgroundColor: colors.soft },
  reportType: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 18, borderRadius: 22, flexShrink: 1 },
  reportTypeSelected: { backgroundColor: colors.primary },
  reportTypeText: { color: colors.primary, fontSize: 14, fontWeight: '700', flexShrink: 1 },
  reportTypeTextSelected: { color: colors.onPrimary },
  pressed: { opacity: 0.7 },
});
