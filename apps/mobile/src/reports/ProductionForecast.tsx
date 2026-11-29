import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { newUuid } from '@/src/production/api';
import { useSession } from '@/src/session/SessionProvider';
import { createResponseGuard, forecastApi, type ForecastEnvelope } from '@/src/reports/forecastApi';
import { Body, Heading, Loading, Notice, Pill, layout } from '@/src/ui/components';
import { CompactAction } from '@/src/ui/CompactAction';
import { friendlyDate } from '@/src/ui/theme';

export interface ForecastAttempts {
  current: Map<string, string>;
}

export function ProductionForecast({ logId, attempts, onRequestingChange }: {
  logId?: string;
  attempts: ForecastAttempts;
  onRequestingChange: (requesting: boolean) => void;
}) {
  const { actor, request, stores } = useSession();
  const api = useMemo(() => forecastApi(request), [request]);
  const [data, setData] = useState<ForecastEnvelope | null>(null);
  const [loading, setLoading] = useState(false);
  const [requesting, setRequesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showAllFacts, setShowAllFacts] = useState(false);
  const polls = useRef(0);
  const responses = useRef(createResponseGuard());
  const scope = `${actor?.storeId || 0}:${logId || 'store'}`;

  const load = useCallback(async (poll = false) => {
    const current = responses.current.begin();
    if (!poll) setLoading(true);
    setError(null);
    try {
      const next = await api.get(logId);
      if (responses.current.current(current)) {
        setData(next);
      }
    } catch (failure) {
      if (responses.current.current(current)) {
        setError(failure instanceof Error ? failure.message : 'The production forecast could not be loaded.');
      }
    } finally {
      if (!poll && responses.current.current(current)) setLoading(false);
    }
  }, [api, logId]);

  useEffect(() => {
    polls.current = 0;
    responses.current.invalidate();
    setData(null);
    setError(null);
    setRequesting(false);
    setShowAllFacts(false);
    void load();
    return () => { responses.current.invalidate(); };
  }, [load]);

  useEffect(() => {
    onRequestingChange(requesting);
  }, [onRequestingChange, requesting]);

  useEffect(() => () => onRequestingChange(false), [onRequestingChange]);

  useEffect(() => {
    if (!data || !['queued', 'processing'].includes(data.status) || polls.current >= 3) return;
    const timer = setTimeout(() => {
      polls.current += 1;
      void load(true);
    }, 2500);
    return () => clearTimeout(timer);
  }, [data, load]);

  if (!actor) return null;
  const store = stores.find(item => item.storeId === actor.storeId);
  const requestForecast = async () => {
    const current = responses.current.begin();
    const requestId = attempts.current.get(scope) || newUuid();
    attempts.current.set(scope, requestId);
    setRequesting(true);
    setError(null);
    try {
      const next = await api.request(actor.storeId, logId, requestId);
      if (responses.current.current(current)) {
        polls.current = 0;
        setData(next);
        attempts.current.delete(scope);
      }
    } catch (failure) {
      if (responses.current.current(current)) {
        setError(failure instanceof Error ? failure.message : 'The forecast request is uncertain. Retrying will not create a duplicate.');
      }
    } finally {
      if (responses.current.current(current)) setRequesting(false);
    }
  };

  const item = data?.forecast;
  const sparse = Boolean(item && item.coverage.productionDays < 7);
  const canRequest = data?.status === 'not_requested' || data?.status === 'failed' || item?.stale;
  return <View style={styles.content}>
    <View style={styles.scope}>
      <View style={layout.flex}>
        <Heading>{logId ? 'Report forecast' : 'Store forecast'}</Heading>
        <Body muted>{store?.storeName || 'Current store'} · {logId ? 'Selected production report' : 'Store-wide history'}</Body>
      </View>
      {item?.stale ? <Pill label="Stale" /> : data ? <Pill label={data.status.replace('_', ' ')} /> : null}
    </View>
    <Body>Planning only. Forecasts never change recipes, production, or inventory.</Body>
    <Notice message={error} kind="error" />
    {loading ? <Loading label="Checking forecast status…" />
      : data?.status === 'unavailable' ? <Notice message={data.error || 'Production forecasts are unavailable.'} />
      : data?.status === 'failed' ? <Notice message={data.error || 'The forecast could not be prepared.'} kind="error" />
      : data?.status === 'queued' || data?.status === 'processing' ? <Notice message="Preparing forecast. Refresh to check again." />
      : data?.status === 'not_requested' ? <Body muted>No forecast yet.</Body> : null}

    {item ? <>
      <View style={layout.wrap}>
        <Pill label={`As of ${item.asOf}`} />
        <Pill label={`${item.coverage.productionDays}/${item.coverage.windowDays} production days`} />
        <Pill label={`${item.coverage.productionReports} production reports`} />
        <Pill label={`${item.coverage.shiftReports} shift reports`} />
        {item.coverage.truncated ? <Pill label="Partial history" /> : null}
      </View>
      {item.generatedAt ? <Body muted>Generated {friendlyDate(item.generatedAt)}</Body> : null}
      {sparse ? <Notice message="Forecasts need at least 7 production days. Recorded facts remain available." /> : null}

      <View style={styles.section}>
        <Heading>Recorded facts</Heading>
        {!item.facts.daily.length ? <Body muted>No production facts are available in this window.</Body>
          : item.facts.daily.slice(0, showAllFacts ? undefined : 12).map((fact, index) =>
            <Body key={`${fact.date}:${fact.recipeId}:${index}`}>{fact.date} · {fact.name} · {fact.batches} batch{fact.batches === 1 ? '' : 'es'}</Body>)}
        {item.facts.ingredients.slice(0, showAllFacts ? undefined : 12).map((fact, index) =>
          <Body key={`${fact.productId}:${index}`}>{fact.name} · used {fact.usedAmount} {fact.baseUnit} · available {fact.quantity === null ? 'unknown' : `${fact.quantity} ${fact.baseUnit}`}</Body>)}
        {item.facts.daily.length > 12 || item.facts.ingredients.length > 12 ?
          <CompactAction label={showAllFacts ? 'Show fewer forecast facts' : 'Show all forecast facts'}
            title={showAllFacts ? 'Show fewer facts' : `Show all facts (${item.facts.daily.length + item.facts.ingredients.length})`}
            icon={showAllFacts ? 'chevron-up' : 'chevron-down'} variant="quiet" onPress={() => setShowAllFacts(value => !value)} /> : null}
      </View>

      {item.analysis ? <View style={styles.section}>
        <Heading>Analysis</Heading>
        <Body>{item.analysis.summary}</Body>
        {item.analysis.trends.map((trend, index) => <Body key={`trend:${index}`}>• {trend}</Body>)}
        {item.analysis.recommendations.length ? <Heading>Suggestions</Heading> : null}
        {item.analysis.recommendations.map((recommendation, index) =>
          <Body key={`${recommendation.recipeId}:${index}`}>• {recommendation.day}: {recommendation.name}, {recommendation.batches} batches — {recommendation.rationale}</Body>)}
        {item.analysis.risks.map((risk, index) => <Notice key={`risk:${index}`} message={risk} />)}
        {item.analysis.limitations.map((limitation, index) => <Body key={`limit:${index}`} muted>Limit: {limitation}</Body>)}
      </View> : !sparse && data?.status === 'ready' ? <Body muted>No forecast analysis is available. Recorded facts remain authoritative.</Body> : null}
    </> : null}

    <View style={styles.actions}>
      <CompactAction label="Refresh forecast" title="Refresh" icon="refresh-outline" variant="secondary"
        disabled={loading || requesting} onPress={() => { polls.current = 0; void load(); }} />
      {canRequest ? <CompactAction label={item?.stale ? 'Regenerate forecast' : 'Request forecast'}
        title={item?.stale ? 'Regenerate forecast' : 'Request forecast'} icon="sparkles-outline"
        loading={requesting} disabled={loading} onPress={() => { void requestForecast(); }} /> : null}
    </View>
  </View>;
}

const styles = StyleSheet.create({
  content: { width: '100%', gap: 16 },
  scope: { width: '100%', flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  section: { width: '100%', gap: 10 },
  actions: { width: '100%', flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
});
