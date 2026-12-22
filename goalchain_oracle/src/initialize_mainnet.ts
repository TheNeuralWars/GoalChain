import pkg from "@coral-xyz/anchor";
const { BN } = pkg;
import * as anchor from "@coral-xyz/anchor";
import {
  Connection,
  Keypair,
  PublicKey,
  SystemProgram,
  Transaction,
} from "@solana/web3.js";
import * as fs from "fs";
import * as path from "path";
import * as dotenv from "dotenv";
import { fileURLToPath } from "url";
import { getPriorityFeeInstructions } from "./priorityFees.js";
import {
  getRpcUrl,
  getProgramId,
  idl as sdkIdl,
  assertDevnetCluster,
  validateDevnetRpcUrl,
  verifyDevnetConnection,
} from "@goalchain/sdk";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

dotenv.config();

async function main() {
  const cluster = assertDevnetCluster(process.env.GOALCHAIN_CLUSTER);
  const rpcUrl = validateDevnetRpcUrl(getRpcUrl());
  const programIdStr = getProgramId().toBase58();
  const adminKeypairPath =
    process.env.ADMIN_KEYPAIR_PATH || "~/.config/solana/id.json";

  // Config Parameters
  const oraclePubkeyStr = process.env.ORACLE_AUTHORITY_PUBKEY;
  const treasuryTokenAccountStr = process.env.TREASURY_TOKEN_ACCOUNT;
  const jackpotTokenAccountStr = process.env.JACKPOT_TOKEN_ACCOUNT;
  const rawFeeBps = (process.env.FEE_BPS || "100").trim();
  const rawCutoffSeconds = (process.env.CUTOFF_BUFFER_SECONDS || "900").trim();
  const feeBps = /^\d+$/.test(rawFeeBps) ? Number(rawFeeBps) : Number.NaN; // default 1%
  const cutoffSeconds = /^\d+$/.test(rawCutoffSeconds) ? Number(rawCutoffSeconds) : Number.NaN; // default 15 mins

  if (!Number.isSafeInteger(feeBps) || feeBps < 0 || feeBps > 10000) {
    throw new RangeError(`Invalid FEE_BPS "${process.env.FEE_BPS}": must be an integer in [0, 10000].`);
  }
  if (!Number.isSafeInteger(cutoffSeconds) || cutoffSeconds < 0) {
    throw new RangeError(`Invalid CUTOFF_BUFFER_SECONDS "${process.env.CUTOFF_BUFFER_SECONDS}": must be >= 0.`);
  }

  if (!oraclePubkeyStr || !treasuryTokenAccountStr) {
    console.error(
      "❌ Error: ORACLE_AUTHORITY_PUBKEY and TREASURY_TOKEN_ACCOUNT must be defined in env.",
    );
    process.exit(1);
  }

  const programId = new PublicKey(programIdStr);
  const oracleAuthority = new PublicKey(oraclePubkeyStr);
  const treasuryTokenAccount = new PublicKey(treasuryTokenAccountStr);
  const jackpotTokenAccount = new PublicKey(
    jackpotTokenAccountStr || treasuryTokenAccountStr,
  );

  console.log(`🚀 GoalChain Devnet Config Initializer (cluster=${cluster})`);
  console.log(`=======================================`);
  console.log(`RPC URL:                  ${rpcUrl}`);
  console.log(`Program ID:               ${programId.toBase58()}`);
  console.log(`Admin Keypair Path:       ${adminKeypairPath}`);
  console.log(`Oracle Authority:         ${oracleAuthority.toBase58()}`);
  console.log(`Treasury Token Account:   ${treasuryTokenAccount.toBase58()}`);
  console.log(`Jackpot Token Account:    ${jackpotTokenAccount.toBase58()}`);
  console.log(`Fee Bps:                  ${feeBps} (${feeBps / 100}%)`);
  console.log(
    `Cutoff Buffer (sec):      ${cutoffSeconds} (${cutoffSeconds / 60} mins)`,
  );
  console.log(`=======================================`);

  // Load admin wallet
  const resolvedPath = adminKeypairPath.startsWith("~")
    ? adminKeypairPath.replace("~", process.env.HOME || "")
    : adminKeypairPath;
  const secretKey = JSON.parse(
    fs.readFileSync(path.resolve(resolvedPath), "utf8"),
  );
  const adminKeypair = Keypair.fromSecretKey(new Uint8Array(secretKey));
  const wallet = new anchor.Wallet(adminKeypair);

  const connection = new Connection(rpcUrl, "confirmed");
  const verifiedCluster = await verifyDevnetConnection(connection);
  console.log(`Verified Sandbox Cluster: ${verifiedCluster}`);
  const provider = new anchor.AnchorProvider(connection, wallet, {
    commitment: "confirmed",
  });
  anchor.setProvider(provider);

  // Load program IDL (local build when present, otherwise bundled @goalchain/sdk IDL)
  const localIdlPath = path.join(
    __dirname,
    "../../goalchain_program/target/idl/goalchain_program.json",
  );
  const loadedIdl = fs.existsSync(localIdlPath)
    ? JSON.parse(fs.readFileSync(localIdlPath, "utf8"))
    : sdkIdl;
  const effectiveIdl = { ...loadedIdl, address: programId.toBase58() };
  const program = new anchor.Program(effectiveIdl, provider) as any;

  const [configPda] = PublicKey.findProgramAddressSync(
    [Buffer.from("config")],
    programId,
  );
  console.log(`Config PDA derived:       ${configPda.toBase58()}`);

  const configInfo = await connection.getAccountInfo(configPda);
  let method: any;

  if (!configInfo) {
    console.log(`📝 Config PDA not initialized. Initializing new config...`);
    method = program.methods
      .initializeConfig(
        oracleAuthority,
        treasuryTokenAccount,
        jackpotTokenAccount,
        feeBps,
        new BN(cutoffSeconds),
        new BN(2 * anchor.web3.LAMPORTS_PER_SOL),
        true,
      )
      .accounts({
        admin: wallet.publicKey,
        config: configPda,
        systemProgram: SystemProgram.programId,
      } as any);
  } else {
    console.log(`📝 Config PDA already exists. Updating existing config...`);
    method = program.methods
      .updateConfig(
        oracleAuthority,
        treasuryTokenAccount,
        jackpotTokenAccount,
        feeBps,
        new BN(cutoffSeconds),
        new BN(2 * anchor.web3.LAMPORTS_PER_SOL),
        true,
      )
      .accounts({
        admin: wallet.publicKey,
        config: configPda,
      } as any);
  }

  const instruction = await method.instruction();
  const accountKeys = [wallet.publicKey.toBase58(), configPda.toBase58()];
  const priorityFeeIxs = await getPriorityFeeInstructions(
    connection,
    accountKeys,
    250000,
  );

  const tx = new Transaction().add(...priorityFeeIxs, instruction);
  const latestBlockhash = await connection.getLatestBlockhash();
  tx.recentBlockhash = latestBlockhash.blockhash;
  tx.feePayer = wallet.publicKey;

  console.log(`✍️ Signing and sending transaction with priority fees...`);
  const signedTx = await wallet.signTransaction(tx);
  const rawTx = signedTx.serialize();
  const txid = await connection.sendRawTransaction(rawTx, {
    skipPreflight: false,
    preflightCommitment: "confirmed",
  });

  console.log(`⏳ Confirming transaction: ${txid}...`);
  await connection.confirmTransaction(
    {
      signature: txid,
      blockhash: latestBlockhash.blockhash,
      lastValidBlockHeight: latestBlockhash.lastValidBlockHeight,
    },
    "confirmed",
  );

  console.log(`✅ Devnet Configuration successfully applied! Tx: ${txid}`);
}

main().catch((err) => {
  console.error("❌ Critical Error initializing config:", err);
  process.exit(1);
});
