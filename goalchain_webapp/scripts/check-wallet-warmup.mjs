// check-wallet-warmup.mjs — guards the wallet-stack warm-up scoping
// (auto-improve 2026-12-18). Two layers:
//   1. Unit tests for src/wallet/warmupPolicy.ts (imported directly; Node runs
//      type-stripped TS).
//   2. Static wiring checks on src/wallet/gate.tsx + ConnectButton.tsx so the
//      remount-before-interaction guarantee cannot silently regress.
// Exit 0 = all checks pass. Run: node scripts/check-wallet-warmup.mjs
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const { isWalletFreeRoute } = await import(join(root, 'src/wallet/warmupPolicy.ts'));

let pass = 0;
let fail = 0;
const check = (ok, label) => {
  if (ok) { pass++; console.log(`PASS - ${label}`); }
  else { fail++; console.log(`FAIL - ${label}`); }
};

// 1. Policy unit tests.
for (const p of ['/reader', '/reader/', '/read', '/read/', '/reader/the-neural-wars-book-1', '/studio', '/editorial', '/presskit']) {
  check(isWalletFreeRoute(p) === true, `wallet-free: ${p}`);
}
for (const p of ['/', '/estadio', '/club', '/dashboard', '/coleccion', '/defi', '/staking', '/goalworld', '/hub', '/crear-usuario', '/perfil/nico', '/readerx', '/presskitx', '/no-such-page']) {
  check(isWalletFreeRoute(p) === false, `wallet-relevant (warm at idle): ${p}`);
}

// 2. Static wiring checks.
const gate = readFileSync(join(root, 'src/wallet/gate.tsx'), 'utf8');
const bridgeIdx = gate.indexOf('export function WalletGateBridge');
const providerIdx = gate.indexOf('export function WalletGateProvider');
const warmupCallIdx = gate.indexOf('prefetchOnIdle([{ prefetch: gate.warmup }])');

check(providerIdx !== -1 && bridgeIdx !== -1, 'WalletGateProvider and WalletGateBridge are defined');
check(warmupCallIdx !== -1, 'bridge warm-up calls prefetchOnIdle([{ prefetch: gate.warmup }])');
check(warmupCallIdx > bridgeIdx, 'the idle warm-up lives in WalletGateBridge (router-aware), not in the provider');
check(
  gate.indexOf('prefetchOnIdle(', providerIdx) > bridgeIdx,
  'no other prefetchOnIdle warm-up call remains inside WalletGateProvider',
);
check(/if \(isWalletFreeRoute\(pathname\)\) return;/.test(gate), 'warm-up is gated on isWalletFreeRoute(pathname)');
check(/const \{ pathname \} = useLocation\(\);/.test(gate), 'WalletGateBridge reads the route via useLocation');
check(
  /export function WalletRequired[\s\S]*?gate\.ensure\(\);/.test(gate),
  'WalletRequired still calls gate.ensure() on mount (stack loads for wallet panels)',
);
const warmupBlock = gate.slice(gate.indexOf('const warmup = useCallback'), gate.indexOf('const openModal = useCallback'));
check(warmupBlock.includes('setStackReady(true)'), 'warmup() marks the stack ready');
check(!warmupBlock.includes('setStatus('), 'warmup() does not flip status (loading state reserved for ensure())');

const connect = readFileSync(join(root, 'src/wallet/ConnectButton.tsx'), 'utf8');
check(/onPointerEnter=\{gate\.ensure\}/.test(connect) && /onFocus=\{gate\.ensure\}/.test(connect), 'ConnectButton still preloads the stack on hover/focus');
check(/onClick=\{gate\.openModal\}/.test(connect), 'ConnectButton still queues the modal on click');

console.log(`OVERALL: ${fail === 0 ? 'PASS' : 'FAIL'} — ${pass} checks, ${fail} failed`);
process.exit(fail === 0 ? 0 : 1);
