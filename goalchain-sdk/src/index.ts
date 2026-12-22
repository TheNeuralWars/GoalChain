import { PublicKey } from '@solana/web3.js';
import idl from './goalchain_program.json' with { type: 'json' };

export const PROGRAM_ID = new PublicKey("FbDhM4itBS2Cco7c7PbNvC98Fx7Y5HxqXS1JuXdNcBwg");

export { idl };
export type { GoalchainProgram } from './goalchain_program.js';

// Retry, guardrail, environment, Proof-of-Matchday, Devnet session key, leaderboard verifier, season snapshot, quest DAG, audit chain, and milestone escrow utilities
export * from './utils/retry.js';
export * from './networkGuard.js';
export * from './goalchain_program_environment.js';
export * from './replayProof.js';
export * from './sessionKey.js';
export * from './leaderboardVerifier.js';
export * from './seasonSnapshot.js';
export * from './questDagVerifier.js';
export * from './auditChainVerifier.js';
export * from './milestoneEscrowVerifier.js';

export const SEEDS = {
    CONFIG: "config",
    STAKE: "stake",
    PLAYER: "player",
    RENTAL: "rental",
    WAGER: "wager",
    WAGER_VAULT: "wager_vault",
    FIXTURE: "fixture",
    FIXTURE_VAULT: "fixture_vault",
    LIVE_STATE: "live_state",
    MARKET: "market",
    MARKET_VAULT: "market_vault",
    POSITION: "position",
    SESSION: "session",
};
