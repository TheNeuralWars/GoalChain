/*
 * Solana Explorer Links Helper (Strict Devnet / Localnet Sandbox)
 * Provides devnet-safe explorer URLs for programs and transactions.
 */

import { Connection } from '@solana/web3.js';
import { buildDevnetExplorerUrl } from '@goalchain/sdk';

/**
 * Get devnet-safe explorer URL for a transaction (never targets mainnet).
 */
export function explorerTxUrl(txId: string, connection: Connection): string {
  return buildDevnetExplorerUrl('tx', txId, connection.rpcEndpoint);
}

/**
 * Get devnet-safe explorer URL for a program or account address (never targets mainnet).
 */
export function explorerProgramUrl(programId: string, connection: Connection): string {
  return buildDevnetExplorerUrl('address', programId, connection.rpcEndpoint);
}
