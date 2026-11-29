import React from 'react';
import { createRoot } from 'react-dom/client';
import { ExpoRoot } from 'expo-router/build/ExpoRoot';
import { Stack } from 'expo-router';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { AppState } from 'react-native';
import { useFonts } from 'expo-font';
import { WorkSans_400Regular } from '@expo-google-fonts/work-sans/400Regular';
import { WorkSans_600SemiBold } from '@expo-google-fonts/work-sans/600SemiBold';
import { Newsreader_500Medium } from '@expo-google-fonts/newsreader/500Medium';
import { SessionController } from '../../src/session/controller';
import { SessionContext } from './session';
import { WorkspaceNavigation, WorkspaceProvider } from '../../src/restoration/WorkspaceProvider';
import { FontsReadyContext } from '../../src/ui/Typography';
import { modules as appModules, routeKeys } from 'virtual:shiftly-routes';
import { SavedScansProvider } from '../../src/inventory/scans/SavedScansProvider';
import { savedScansStorage } from './saved-scans';
import { OfflineCountsProvider } from '../../src/inventory/counts/OfflineCountsProvider';
import { createOfflineCountStorage } from '../../src/inventory/counts/offline/storage';
import { checklistFixture } from './checklists-fixture';
import { createNavigationFixture } from './navigation-full-fixtures';

const subscribe = AppState.addEventListener.bind(AppState);
AppState.addEventListener = (event, listener) => event === 'change' ? subscribe(event, listener) : { remove() {} };

const initialUrl = new URL(location.href);
const role = initialUrl.searchParams.get('role') || 'owner';
const signedOut = initialUrl.searchParams.get('auth') === 'signedout';
const reportSend = initialUrl.searchParams.get('report-send');
const parsedReportsCount = Number(initialUrl.searchParams.get('reports-count') ?? '1');
const fixture = createNavigationFixture({
  role: role as 'owner'|'admin'|'manager'|'production'|'crew',
  signedOut,
  reportSend: reportSend === 'pending' || reportSend === 'uncertain' ? reportSend : 'success',
  reportsCount: Number.isInteger(parsedReportsCount) && parsedReportsCount >= 0 && parsedReportsCount <= 20
    ? parsedReportsCount : 1,
  reportRead: initialUrl.searchParams.get('reports-read') === 'error' ? 'error' : 'success',
  forecastSend: initialUrl.searchParams.get('forecast-send') === 'uncertain' ? 'uncertain' : 'success',
});
const { actor, stores } = fixture;
if (initialUrl.searchParams.get('reports') === 'submit-only') actor.capabilities = ['reports.submit'];
const checklists = checklistFixture(actor);
const transport = { send: <T,>(path: string, options?: import('../../src/api/types').RequestOptions) => path.startsWith('/checklists/') ? checklists.send<T>(path, options) : fixture.send<T>(path, options) };
Object.assign(window, { __checklistRequests: checklists.requests, __checklistRelease: checklists.release });
let token: string | null = signedOut ? null : 'full-navigation-fixture';
const controller = new SessionController(transport, { read: async () => token, write: async value => { token = value; }, remove: async () => { token = null; } });
const storage = { read: async () => sessionStorage.getItem('full-navigation.workspace'), write: async (value: string) => { sessionStorage.setItem('full-navigation.workspace', value); }, remove: async () => { sessionStorage.removeItem('full-navigation.workspace'); } };
const countStorage = createOfflineCountStorage({ get: async key => localStorage.getItem(key), set: async (key, value) => { localStorage.setItem(key, value); }, remove: async key => { localStorage.removeItem(key); } }, 'full-navigation.counts');

function RootLayout() {
  const [fontsReady] = useFonts({ WorkSans_400Regular, WorkSans_600SemiBold, Newsreader_500Medium });
  React.useEffect(() => { void controller.restore(); }, []);
  return <FontsReadyContext.Provider value={fontsReady}><SafeAreaProvider><SessionContext.Provider value={controller}>
    <SavedScansProvider session={controller} storage={savedScansStorage}><OfflineCountsProvider session={controller} storage={countStorage}>
      <WorkspaceProvider session={controller} storage={storage}><WorkspaceNavigation session={controller}/><Stack screenOptions={{headerShown:false}}/></WorkspaceProvider>
    </OfflineCountsProvider></SavedScansProvider>
  </SessionContext.Provider></SafeAreaProvider></FontsReadyContext.Provider>;
}
const modules = { ...appModules, './_layout.tsx': { default: RootLayout } };
const context = Object.assign((id: string) => modules[id as keyof typeof modules], { resolve: (key: string) => key, id: 'shiftly-full-navigation', keys: () => Object.keys(modules) });
declare global { interface Window {
  __shiftlyRouteKeys: string[];
  __unexpectedFixtureRequests: string[];
  __fixtureRequests: typeof fixture.requests;
  __reportSendGate: typeof fixture.reportSendGate;
} }
window.__shiftlyRouteKeys = routeKeys;
window.__unexpectedFixtureRequests = fixture.unexpectedRequests;
window.__fixtureRequests = fixture.requests;
window.__reportSendGate = fixture.reportSendGate;
createRoot(document.getElementById('root')!).render(<ExpoRoot context={context} location={location.href}/>);
