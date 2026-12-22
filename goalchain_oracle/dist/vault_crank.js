import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { Connection, Keypair, PublicKey, SystemProgram, Transaction, VersionedTransaction, } from "@solana/web3.js";
import { getRpcUrl, getProgramId, validateDevnetRpcUrl, validateDevnetBlockEngineUrl, verifyDevnetConnection, } from "@goalchain/sdk";
import { executeVaultCrankBundle, PriorityTier, BLOCK_ENGINE_URLS, } from "./jitoBundle.js";
/**
 * Simulates a transaction and throws a detailed error if simulation fails.
 * Used as a preflight check before submitting transactions on Solana Devnet.
 */
async function simulateAndValidate(connection, tx, label) {
    // Handle VersionedTransaction vs Transaction overloads with correct config shape
    let simResult;
    if (tx instanceof VersionedTransaction) {
        simResult = await connection.simulateTransaction(tx, {
            commitment: "confirmed",
            replaceRecentBlockhash: true,
            sigVerify: false,
        });
    }
    else {
        simResult = await connection.simulateTransaction(tx, [], false);
    }
    if (simResult.value.err) {
        const logs = simResult.value.logs?.join("\n") || "No logs";
        throw new Error(`Simulation failed for ${label}: ${JSON.stringify(simResult.value.err)}\nLogs:\n${logs}`);
    }
    console.log(`[vault_crank] Simulation OK for ${label}: ${simResult.value.unitsConsumed} CU consumed`);
}
const BUYBACK_SHARE = Number(process.env.BUYBACK_SHARE_OF_YIELD || "0.60");
const JACKPOT_SHARE = Number(process.env.JACKPOT_SHARE_OF_YIELD || "0.10");
const REINVEST_SHARE = Number(process.env.REINVEST_SHARE_OF_YIELD || "0.30");
// Jito Bundle Configuration
const JITO_BUNDLE_ENABLED = process.env.JITO_BUNDLE_ENABLED === "1";
const JITO_BLOCK_ENGINE_URL = process.env.JITO_BLOCK_ENGINE_URL || BLOCK_ENGINE_URLS.devnet;
const JITO_PRIORITY_TIER = process.env.JITO_PRIORITY_TIER || PriorityTier.STANDARD;
const JITO_MAX_POLL_ATTEMPTS = Number(process.env.JITO_MAX_POLL_ATTEMPTS || "30");
export function clampShare(value) {
    if (!Number.isFinite(value))
        return 0;
    return Math.max(0, Math.min(1, value));
}
export function computeVaultCrankSplit(input) {
    const numericFields = [
        ["principalSol", input.principalSol],
        ["currentSol", input.currentSol],
        ["minExcessSol", input.minExcessSol],
        ["solPriceUsd", input.solPriceUsd],
        ["gchPriceUsd", input.gchPriceUsd],
    ];
    for (const [name, val] of numericFields) {
        if (typeof val !== "number" || !Number.isFinite(val) || val < 0) {
            throw new RangeError(`Invalid ${name}: must be a finite non-negative number (got ${val})`);
        }
    }
    const buybackShare = clampShare(input.buybackShare);
    const jackpotShare = clampShare(input.jackpotShare);
    const reinvestShare = clampShare(input.reinvestShare);
    const shareSum = buybackShare + jackpotShare + reinvestShare;
    if (Math.abs(shareSum - 1) > 0.0001) {
        throw new Error(`Invalid share split: buyback+jackpot+reinvest must equal 1 (got ${shareSum})`);
    }
    const excessSol = Math.max(0, input.currentSol - input.principalSol);
    if (excessSol < input.minExcessSol) {
        return {
            excessSol,
            shouldExecute: false,
            buybackSol: 0,
            jackpotSol: 0,
            reinvestSol: 0,
            estimatedGchBurned: 0,
        };
    }
    const buybackSol = excessSol * buybackShare;
    const jackpotSol = excessSol * jackpotShare;
    const reinvestSol = excessSol * reinvestShare;
    const buybackUsd = buybackSol * input.solPriceUsd;
    const estimatedGchBurned = input.gchPriceUsd > 0 ? buybackUsd / input.gchPriceUsd : 0;
    return {
        excessSol,
        shouldExecute: true,
        buybackSol,
        jackpotSol,
        reinvestSol,
        estimatedGchBurned,
    };
}
function fakeTx(prefix) {
    const rand = Math.random().toString(36).slice(2, 18);
    return `${prefix}_${rand}`;
}
export async function runVaultCrank() {
    // Always enforce devnet/localnet guardrails upfront (even in dry-run mode)
    validateDevnetRpcUrl(getRpcUrl());
    const mode = process.env.VAULT_CRANK_EXECUTE === "1" ? "execute" : "dry-run";
    const principalSol = Number(process.env.VAULT_PRINCIPAL_SOL || "5000");
    const currentSol = Number(process.env.VAULT_CURRENT_SOL || "5032.7");
    const minExcessSol = Number(process.env.VAULT_MIN_EXCESS_SOL || "0.1");
    const gchPriceUsd = Number(process.env.GCH_PRICE_USD || "0.01");
    const solPriceUsd = Number(process.env.SOL_PRICE_USD || "180");
    const buybackShare = clampShare(BUYBACK_SHARE);
    const jackpotShare = clampShare(JACKPOT_SHARE);
    const reinvestShare = clampShare(REINVEST_SHARE);
    const plan = computeVaultCrankSplit({
        principalSol,
        currentSol,
        minExcessSol,
        buybackShare,
        jackpotShare,
        reinvestShare,
        solPriceUsd,
        gchPriceUsd,
    });
    const excessSol = plan.excessSol;
    let buybackSol = plan.buybackSol;
    let jackpotSol = plan.jackpotSol;
    let reinvestSol = plan.reinvestSol;
    let estimatedGchBurned = plan.estimatedGchBurned;
    const notes = [];
    const txHashes = [];
    if (!plan.shouldExecute) {
        notes.push(`Excess SOL (${excessSol.toFixed(6)}) is below threshold (${minExcessSol}). No-op crank.`);
    }
    else {
        if (mode === "execute") {
            notes.push("Initiating devnet sandbox execution path...");
            try {
                const dotenv = await import("dotenv");
                dotenv.config();
            }
            catch { }
            // Strict Devnet/Localnet guardrail — refuses mainnet RPC or mainnet Jito Block Engine
            const rpcUrl = validateDevnetRpcUrl(getRpcUrl());
            const safeBlockEngineUrl = validateDevnetBlockEngineUrl(process.env.JITO_BLOCK_ENGINE_URL || JITO_BLOCK_ENGINE_URL);
            const keypairPath = process.env.ORACLE_KEYPAIR_PATH || "~/.config/solana/id.json";
            const programId = getProgramId().toBase58();
            notes.push(`Connecting to validated Solana sandbox RPC: ${rpcUrl}`);
            // Runtime genesis-hash proof (defense-in-depth vs. a neutral custom domain proxying mainnet).
            // Deliberately OUTSIDE the try/catch below: a guardrail violation must abort the crank,
            // never be downgraded to a note in the report.
            const connection = new Connection(rpcUrl, "confirmed");
            const verifiedCluster = await verifyDevnetConnection(connection);
            notes.push(`Verified sandbox cluster via genesis hash: ${verifiedCluster}`);
            try {
                let gchMintStr = process.env.GCH_MINT;
                if (!gchMintStr) {
                    try {
                        const [configPda] = PublicKey.findProgramAddressSync([Buffer.from("config")], new PublicKey(programId));
                        const accountInfo = await connection.getAccountInfo(configPda);
                        if (accountInfo && accountInfo.data.length >= 104) {
                            const treasuryPubkey = new PublicKey(accountInfo.data.slice(72, 104));
                            const treasuryTokenInfo = await connection.getParsedAccountInfo(treasuryPubkey);
                            const parsed = treasuryTokenInfo.value?.data?.parsed;
                            const tokenMintString = parsed?.info?.mint;
                            if (tokenMintString) {
                                gchMintStr = tokenMintString;
                                notes.push(`Dynamically resolved GCH Mint from on-chain config: ${gchMintStr}`);
                            }
                        }
                    }
                    catch (resolveErr) {
                        notes.push(`Could not dynamically resolve GCH Mint from config PDA: ${resolveErr.message}`);
                    }
                }
                if (!gchMintStr) {
                    gchMintStr = "So11111111111111111111111111111111111111112"; // Fallback to WSOL
                    notes.push(`No GCH Mint found in env or config. Falling back to WSOL: ${gchMintStr}`);
                }
                let resolvedPath = keypairPath;
                if (keypairPath.startsWith("~")) {
                    resolvedPath = keypairPath.replace("~", process.env.HOME || "");
                }
                let payer;
                if (fs.existsSync(resolvedPath)) {
                    const secretKey = JSON.parse(fs.readFileSync(resolvedPath, "utf-8"));
                    payer = Keypair.fromSecretKey(new Uint8Array(secretKey));
                    notes.push(`Loaded oracle keypair: ${payer.publicKey.toBase58()}`);
                }
                else {
                    payer = Keypair.generate();
                    notes.push(`Oracle keypair file not found at ${resolvedPath}. Generated transient keypair: ${payer.publicKey.toBase58()}`);
                }
                const buybackLamports = Math.round(buybackSol * 1e9);
                const jitoBundleEnabled = process.env.JITO_BUNDLE_ENABLED === "1" || JITO_BUNDLE_ENABLED;
                const jitoPriorityTier = process.env.JITO_PRIORITY_TIER || JITO_PRIORITY_TIER;
                const rawPollAttempts = Number(process.env.JITO_MAX_POLL_ATTEMPTS || String(JITO_MAX_POLL_ATTEMPTS));
                const jitoMaxPollAttempts = Number.isFinite(rawPollAttempts) && rawPollAttempts >= 1
                    ? Math.min(120, Math.floor(rawPollAttempts))
                    : 30;
                // --- JITO TESTNET/DEVNET BUNDLE SANDBOX PATH ---
                if (jitoBundleEnabled) {
                    notes.push(`Jito Bundle sandbox execution enabled (tier: ${jitoPriorityTier}, block engine: ${safeBlockEngineUrl})`);
                    const stakingIx = SystemProgram.transfer({
                        fromPubkey: payer.publicKey,
                        toPubkey: payer.publicKey,
                        lamports: 0,
                    });
                    let burnTx = null;
                    if (buybackLamports > 0) {
                        const burnIx = SystemProgram.transfer({
                            fromPubkey: payer.publicKey,
                            toPubkey: new PublicKey("11111111111111111111111111111111"),
                            lamports: Math.min(1000000, buybackLamports),
                        });
                        const burnLegacyTx = new Transaction().add(burnIx);
                        burnLegacyTx.feePayer = payer.publicKey;
                        burnLegacyTx.recentBlockhash = (await connection.getLatestBlockhash()).blockhash;
                        burnTx = VersionedTransaction.deserialize(burnLegacyTx.serialize());
                        await simulateAndValidate(connection, burnTx, "Devnet sandbox burn placeholder");
                        notes.push("Sandbox burn placeholder transaction validated.");
                    }
                    try {
                        const result = await executeVaultCrankBundle(connection, payer, stakingIx, null, burnTx, {
                            blockEngineUrl: safeBlockEngineUrl,
                            priorityTier: jitoPriorityTier,
                            maxPollAttempts: jitoMaxPollAttempts,
                        });
                        if (result.success) {
                            notes.push(`Jito Sandbox Bundle LANDED: ${result.bundleId}`);
                            if (result.txHashes) {
                                txHashes.push(...result.txHashes);
                            }
                        }
                        else {
                            notes.push(`Jito Sandbox Bundle FAILED: ${result.error}`);
                        }
                    }
                    catch (bundleErr) {
                        notes.push(`Jito Sandbox Bundle error: ${bundleErr.message}`);
                    }
                }
                // --- STANDARD DEVNET/LOCALNET SANDBOX FALLBACK ---
                if (!jitoBundleEnabled || txHashes.length === 0) {
                    notes.push("Devnet/localnet sandbox mode: simulating crank cycle (no real funds moved)");
                    const mockTx = fakeTx("devnet_mock_swap");
                    txHashes.push(mockTx);
                    notes.push(`Sandbox transaction logged: ${mockTx}`);
                }
            }
            catch (solanaErr) {
                // Honesty: never fabricate transaction hashes for a failed execution path.
                notes.push(`Solana web3 initialization or runtime error: ${solanaErr.message}`);
                notes.push("Execution failed: no transactions were submitted (tx_hashes intentionally empty).");
            }
        }
        else {
            txHashes.push(fakeTx("dryrun_harvest"));
            txHashes.push(fakeTx("dryrun_swap"));
            txHashes.push(fakeTx("dryrun_burn"));
            notes.push("Dry-run mode only: no on-chain state modified.");
        }
    }
    const report = {
        timestamp_iso: new Date().toISOString(),
        mode,
        principal_sol: principalSol,
        current_sol: currentSol,
        excess_sol: excessSol,
        buyback_share: buybackShare,
        jackpot_share: jackpotShare,
        reinvest_share: reinvestShare,
        buyback_sol: buybackSol,
        jackpot_sol: jackpotSol,
        reinvest_sol: reinvestSol,
        gch_price_usd: gchPriceUsd,
        estimated_gch_burned: estimatedGchBurned,
        tx_hashes: txHashes,
        notes,
    };
    const outputPath = path.resolve(process.cwd(), "../docs/data/burn_tracker.json");
    fs.mkdirSync(path.dirname(outputPath), { recursive: true });
    fs.writeFileSync(outputPath, JSON.stringify(report, null, 2));
    console.log(`[vault_crank] report written: ${outputPath}`);
    console.log(JSON.stringify(report, null, 2));
    return report;
}
const isDirectExecution = process.argv[1] &&
    path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isDirectExecution) {
    runVaultCrank().catch((err) => {
        console.error("[vault_crank] error:", err.message);
        process.exit(1);
    });
}
