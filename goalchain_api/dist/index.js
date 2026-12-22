"use strict";
var __importDefault = (this && this.__importDefault) || function (mod) {
    return (mod && mod.__esModule) ? mod : { "default": mod };
};
Object.defineProperty(exports, "__esModule", { value: true });
exports.devnetSessionRelayer = exports.app = void 0;
const express_1 = __importDefault(require("express"));
const cors_1 = __importDefault(require("cors"));
const dotenv_1 = __importDefault(require("dotenv"));
const path_1 = __importDefault(require("path"));
const web3_js_1 = require("@solana/web3.js");
const anchor_1 = require("@coral-xyz/anchor");
const sdk_1 = require("@goalchain/sdk");
const fs_1 = __importDefault(require("fs"));
const child_process_1 = require("child_process");
const security_1 = require("./security");
const tacticalAnalyzer_1 = require("./services/tacticalAnalyzer");
const devnetRelayer_1 = require("./services/devnetRelayer");
dotenv_1.default.config({ path: path_1.default.resolve(__dirname, "../../.env") });
exports.app = (0, express_1.default)();
const port = process.env.PORT || 3001;
const allowedOrigins = (0, security_1.getAllowedCorsOrigins)();
const publicWriteLimiter = (0, security_1.createBoundedRateLimiter)({
    windowMs: 60_000,
    maxRequests: Number(process.env.API_PUBLIC_RATE_LIMIT_PER_MIN || "60"),
    maxEntries: 2048,
    trustProxy: false,
});
exports.app.use((0, cors_1.default)({
    origin: (origin, callback) => {
        if (!origin)
            return callback(null, true);
        const normalized = origin.replace(/\/$/, "");
        if (allowedOrigins.has(normalized)) {
            return callback(null, true);
        }
        const err = new Error(`Origin not allowed by CORS policy: ${origin}`);
        err.status = 403;
        err.code = "CORS_ORIGIN_DENIED";
        return callback(err);
    },
}));
exports.app.use(express_1.default.json({ limit: "64kb" }));
function requireOpsAuth(req, res, next) {
    const auth = (0, security_1.isAuthorizedOpsRequest)(req.headers, req.socket?.remoteAddress);
    if (!auth.authorized) {
        return res.status(401).json({
            error: "Unauthorized ops request",
            reason: auth.reason,
        });
    }
    return next();
}
const connection = (0, sdk_1.getConnection)("confirmed");
// Provider placeholder (readonly)
const provider = new anchor_1.AnchorProvider(connection, {}, {
    commitment: "confirmed",
});
const program = new anchor_1.Program(sdk_1.idl, provider);
function parseCsv(content) {
    const lines = content
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean);
    if (lines.length < 2)
        return [];
    const parseLine = (line) => {
        const out = [];
        let current = "";
        let inQuotes = false;
        for (let i = 0; i < line.length; i += 1) {
            const ch = line[i];
            if (ch === '"') {
                const next = line[i + 1];
                if (inQuotes && next === '"') {
                    current += '"';
                    i += 1;
                }
                else {
                    inQuotes = !inQuotes;
                }
            }
            else if (ch === "," && !inQuotes) {
                out.push(current);
                current = "";
            }
            else {
                current += ch;
            }
        }
        out.push(current);
        return out;
    };
    const headers = parseLine(lines[0]).map((h) => h.trim());
    return lines.slice(1).map((line) => {
        const values = parseLine(line);
        const row = Object.create(null);
        headers.forEach((header, idx) => {
            if (header === "__proto__" || header === "constructor" || header === "prototype") {
                return;
            }
            row[header] = (values[idx] ?? "").trim();
        });
        return row;
    });
}
function num(value, fallback = 0) {
    if (typeof value === "number" && Number.isFinite(value))
        return value;
    if (typeof value === "string" && value.trim().length > 0) {
        const parsed = Number(value);
        if (Number.isFinite(parsed))
            return parsed;
    }
    return fallback;
}
function envNum(name, fallback) {
    const value = process.env[name];
    if (!value)
        return fallback;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : fallback;
}
const healthAlertState = {
    lastSentAt: 0,
    lastStatus: "healthy",
};
async function buildEconomyMetricsPayload() {
    const canonicalPath = path_1.default.resolve(__dirname, "../../docs/ECONOMIC_CANONICAL_CONFIG.json");
    const burnTrackerPath = path_1.default.resolve(__dirname, "../../docs/data/burn_tracker.json");
    const scenariosPath = path_1.default.resolve(__dirname, "../../docs/data/tokenomics_scenarios.csv");
    const canonicalConfig = fs_1.default.existsSync(canonicalPath)
        ? JSON.parse(fs_1.default.readFileSync(canonicalPath, "utf-8"))
        : null;
    const burnTracker = fs_1.default.existsSync(burnTrackerPath)
        ? JSON.parse(fs_1.default.readFileSync(burnTrackerPath, "utf-8"))
        : null;
    const scenarioRows = fs_1.default.existsSync(scenariosPath)
        ? parseCsv(fs_1.default.readFileSync(scenariosPath, "utf-8"))
        : [];
    const baselineRow = scenarioRows.find((r) => r.scenario_id === "RP_balanced") ??
        scenarioRows.find((r) => r.scenario_id === "S0") ??
        scenarioRows[0] ??
        null;
    const emissions24h = num(baselineRow?.emission_gross_gch);
    const projectedBurn24h = num(baselineRow?.potion_burn_gch) +
        num(baselineRow?.fee_burn_gch) +
        num(baselineRow?.vault_buyback_gch);
    const burn7dFromTracker = num(burnTracker?.estimated_gch_burned);
    const burns7d = burn7dFromTracker > 0 ? burn7dFromTracker : projectedBurn24h > 0 ? projectedBurn24h * 7 : 0;
    const burns24h = burns7d / 7;
    const emissions7d = emissions24h * 7;
    const netEmission24h = emissions24h - burns24h;
    const [configPda] = web3_js_1.PublicKey.findProgramAddressSync([Buffer.from("config")], sdk_1.PROGRAM_ID);
    let onchainConfig = null;
    try {
        const configAccount = await (0, sdk_1.retryRpcCall)(() => program.account.globalConfig.fetch(configPda));
        onchainConfig = {
            feeBps: num(configAccount.feeBps),
            feeBurnBps: num(configAccount.feeBurnBps),
            feeJackpotBps: num(configAccount.feeJackpotBps),
            maxStartersPerManager: num(configAccount.maxStartersPerManager),
            treasuryTokenAccount: configAccount.treasuryTokenAccount?.toBase58?.(),
            jackpotTokenAccount: configAccount.jackpotTokenAccount?.toBase58?.(),
        };
    }
    catch (_err) {
        onchainConfig = null;
    }
    const sinkChecks = [
        canonicalConfig !== null,
        burnTracker !== null,
        baselineRow !== null,
        onchainConfig?.feeBurnBps > 0,
        onchainConfig?.feeJackpotBps > 0,
        onchainConfig?.maxStartersPerManager >= 11,
        Boolean(onchainConfig?.treasuryTokenAccount),
        Boolean(onchainConfig?.jackpotTokenAccount),
    ];
    const sinksImplemented = sinkChecks.filter(Boolean).length;
    const onchainSinkCoverage = Math.round((sinksImplemented / sinkChecks.length) * 10000) / 100;
    const driftReasons = [];
    const maxFeeBps = num(canonicalConfig?.core_parameters?.max_fee_bps);
    if (onchainConfig && maxFeeBps > 0 && onchainConfig.feeBps > maxFeeBps) {
        driftReasons.push("onchain fee_bps exceeds canonical max_fee_bps");
    }
    if (onchainConfig && onchainConfig.maxStartersPerManager !== 11) {
        driftReasons.push("onchain max_starters_per_manager differs from expected 11");
    }
    if (onchainConfig &&
        onchainConfig.feeBurnBps + onchainConfig.feeJackpotBps > 10000) {
        driftReasons.push("fee split bps sum exceeds 10000");
    }
    const emitBurnRatio7d = emissions7d > 0 ? burns7d / emissions7d : 0;
    const vaultBuybackCoverage = emissions24h > 0 ? num(baselineRow?.vault_buyback_gch) / emissions24h : 0;
    return {
        timestamp_iso: new Date().toISOString(),
        kpis: {
            emit_burn_ratio_7d: emitBurnRatio7d,
            onchain_sink_coverage: onchainSinkCoverage,
            config_drift: driftReasons.length,
            vault_buyback_coverage: vaultBuybackCoverage,
        },
        flow_24h: {
            emissions_gch: emissions24h,
            burns_gch: burns24h,
            net_emission_gch: netEmission24h,
        },
        flow_7d: {
            emissions_gch: emissions7d,
            burns_gch: burns7d,
        },
        breakdown: {
            potion_burn_gch: num(baselineRow?.potion_burn_gch),
            fee_burn_gch: num(baselineRow?.fee_burn_gch),
            vault_buyback_gch: num(baselineRow?.vault_buyback_gch),
            treasury_fees_gch: num(baselineRow?.fee_treasury_gch),
        },
        config_drift_reasons: driftReasons,
        source: {
            canonical_config: canonicalPath,
            burn_tracker: burnTrackerPath,
            scenarios_csv: scenariosPath,
            baseline_scenario_id: baselineRow?.scenario_id ?? null,
        },
    };
}
async function buildEconomyHealthPayload() {
    const metrics = await buildEconomyMetricsPayload();
    const thresholds = {
        emit_burn_ratio_min: envNum("KPI_EMIT_BURN_RATIO_MIN", 0.85),
        emit_burn_ratio_max: envNum("KPI_EMIT_BURN_RATIO_MAX", 1.05),
        onchain_sink_coverage_min: envNum("KPI_ONCHAIN_SINK_COVERAGE_MIN", 90),
        config_drift_max: envNum("KPI_CONFIG_DRIFT_MAX", 0),
        vault_buyback_coverage_min: envNum("KPI_VAULT_BUYBACK_COVERAGE_MIN", 0.25),
    };
    const checks = [
        {
            key: "emit_burn_ratio_7d",
            value: metrics.kpis.emit_burn_ratio_7d,
            min: thresholds.emit_burn_ratio_min,
            max: thresholds.emit_burn_ratio_max,
            pass: metrics.kpis.emit_burn_ratio_7d >= thresholds.emit_burn_ratio_min &&
                metrics.kpis.emit_burn_ratio_7d <= thresholds.emit_burn_ratio_max,
        },
        {
            key: "onchain_sink_coverage",
            value: metrics.kpis.onchain_sink_coverage,
            min: thresholds.onchain_sink_coverage_min,
            pass: metrics.kpis.onchain_sink_coverage >= thresholds.onchain_sink_coverage_min,
        },
        {
            key: "config_drift",
            value: metrics.kpis.config_drift,
            max: thresholds.config_drift_max,
            pass: metrics.kpis.config_drift <= thresholds.config_drift_max,
        },
        {
            key: "vault_buyback_coverage",
            value: metrics.kpis.vault_buyback_coverage,
            min: thresholds.vault_buyback_coverage_min,
            pass: metrics.kpis.vault_buyback_coverage >=
                thresholds.vault_buyback_coverage_min,
        },
    ];
    const failingChecks = checks.filter((c) => !c.pass);
    const status = failingChecks.length === 0 ? "healthy" : "warning";
    return {
        timestamp_iso: metrics.timestamp_iso,
        status,
        failing_checks: failingChecks.map((c) => c.key),
        thresholds,
        checks,
        kpis: metrics.kpis,
        config_drift_reasons: metrics.config_drift_reasons,
    };
}
function computeMintGateFromRows(rows, days) {
    const recent = rows.filter((row) => row["emission_gross_gch"]);
    const selected = recent.slice(-Math.max(days, 1));
    if (selected.length === 0) {
        return {
            available: false,
            allow: false,
            action: "mint_pause_48h",
            max_mint_gch: 0,
            emit_7d_gch: 0,
            burn_7d_gch: 0,
            ratio_burn_over_emit: 0,
            reason: "No scenario rows available for mint gate evaluation.",
        };
    }
    const emit = selected.reduce((acc, row) => acc + num(row["emission_gross_gch"]), 0);
    const burn = selected.reduce((acc, row) => acc +
        num(row["potion_burn_gch"]) +
        num(row["fee_burn_gch"]) +
        num(row["vault_buyback_gch"]), 0);
    const ratio = emit > 0 ? burn / emit : 0;
    if (ratio < 0.85) {
        return {
            available: true,
            allow: false,
            action: "mint_pause_48h",
            max_mint_gch: 0,
            emit_7d_gch: emit,
            burn_7d_gch: burn,
            ratio_burn_over_emit: ratio,
            reason: "Burn/emit ratio below 0.85. Pause mint for 48h and increase sink pressure.",
        };
    }
    if (ratio > 1.2) {
        return {
            available: true,
            allow: true,
            action: "mint_review",
            max_mint_gch: Math.floor(emit * 0.05),
            emit_7d_gch: emit,
            burn_7d_gch: burn,
            ratio_burn_over_emit: ratio,
            reason: "Ratio above 1.20. Mint allowed with conservative buffer and treasury review.",
        };
    }
    return {
        available: true,
        allow: true,
        action: "mint_allow",
        max_mint_gch: Math.floor(emit * 0.1),
        emit_7d_gch: emit,
        burn_7d_gch: burn,
        ratio_burn_over_emit: ratio,
        reason: "Ratio in target band (0.85-1.05 / tolerant up to 1.20).",
    };
}
async function buildOpsStatusPayload() {
    const scenariosPath = path_1.default.resolve(__dirname, "../../docs/data/tokenomics_scenarios.csv");
    const burnTrackerPath = path_1.default.resolve(__dirname, "../../docs/data/burn_tracker.json");
    const windowDays = envNum("MINT_GATE_WINDOW_DAYS", 7);
    const staleHours = envNum("OPS_VAULT_CRANK_STALE_HOURS", 48);
    const scenarioRows = fs_1.default.existsSync(scenariosPath)
        ? parseCsv(fs_1.default.readFileSync(scenariosPath, "utf-8"))
        : [];
    const mintGate = computeMintGateFromRows(scenarioRows, windowDays);
    let vaultCrank = {
        available: false,
        stale: true,
        timestamp_iso: null,
        mode: null,
        excess_sol: 0,
        estimated_gch_burned: 0,
        buyback_sol: 0,
        notes: ["burn_tracker.json not found"],
    };
    if (fs_1.default.existsSync(burnTrackerPath)) {
        const tracker = JSON.parse(fs_1.default.readFileSync(burnTrackerPath, "utf-8"));
        const ts = typeof tracker.timestamp_iso === "string" ? tracker.timestamp_iso : null;
        const ageMs = ts ? Date.now() - new Date(ts).getTime() : Number.POSITIVE_INFINITY;
        vaultCrank = {
            available: true,
            stale: ageMs > staleHours * 60 * 60 * 1000,
            timestamp_iso: ts,
            mode: tracker.mode === "execute" ? "execute" : "dry-run",
            excess_sol: num(tracker.excess_sol),
            estimated_gch_burned: num(tracker.estimated_gch_burned),
            buyback_sol: num(tracker.buyback_sol),
            notes: Array.isArray(tracker.notes) ? tracker.notes.map(String) : [],
        };
    }
    let contributorEpoch = {
        available: false,
        builder_fund_pda: null,
        current_epoch: 0,
        total_inflow: 0,
        contributor_allocated: 0,
        latest_epoch: null,
    };
    try {
        const [configPda] = web3_js_1.PublicKey.findProgramAddressSync([Buffer.from("config")], sdk_1.PROGRAM_ID);
        const [builderFundPda] = web3_js_1.PublicKey.findProgramAddressSync([Buffer.from("builder_fund"), configPda.toBuffer()], sdk_1.PROGRAM_ID);
        const builderFund = await (0, sdk_1.retryRpcCall)(() => program.account.builderFund.fetch(builderFundPda));
        const currentEpoch = num(builderFund.currentEpoch);
        contributorEpoch = {
            available: true,
            builder_fund_pda: builderFundPda.toBase58(),
            current_epoch: currentEpoch,
            total_inflow: num(builderFund.totalInflow),
            contributor_allocated: num(builderFund.contributorAllocated),
            latest_epoch: null,
        };
        if (currentEpoch > 0) {
            const epochBuf = Buffer.alloc(8);
            epochBuf.writeBigUInt64LE(BigInt(currentEpoch));
            const [builderEpochPda] = web3_js_1.PublicKey.findProgramAddressSync([Buffer.from("builder_epoch"), builderFundPda.toBuffer(), epochBuf], sdk_1.PROGRAM_ID);
            try {
                const epoch = await (0, sdk_1.retryRpcCall)(() => program.account.builderContributorEpoch.fetch(builderEpochPda));
                contributorEpoch.latest_epoch = {
                    epoch_id: num(epoch.epochId),
                    contributor_pool: num(epoch.contributorPool),
                    contributor_count: num(epoch.contributorCount),
                    finalized: Boolean(epoch.finalized),
                    finalized_at: num(epoch.finalizedAt),
                };
            }
            catch (_epochErr) {
                contributorEpoch.latest_epoch = null;
            }
        }
    }
    catch (_builderErr) {
        contributorEpoch = {
            available: false,
            builder_fund_pda: null,
            current_epoch: 0,
            total_inflow: 0,
            contributor_allocated: 0,
            latest_epoch: null,
        };
    }
    return {
        timestamp_iso: new Date().toISOString(),
        mint_gate: mintGate,
        vault_crank: vaultCrank,
        contributor_epoch: contributorEpoch,
    };
}
async function sendEconomyHealthAlert(health) {
    const webhookUrl = process.env.ECON_HEALTH_ALERT_WEBHOOK_URL;
    if (!webhookUrl) {
        return { sent: false, reason: "webhook_not_configured" };
    }
    const cooldownMinutes = envNum("ECON_HEALTH_ALERT_COOLDOWN_MINUTES", 60);
    const cooldownMs = cooldownMinutes * 60 * 1000;
    const now = Date.now();
    if (now - healthAlertState.lastSentAt < cooldownMs &&
        healthAlertState.lastStatus === health.status) {
        return { sent: false, reason: "cooldown_active" };
    }
    const checkSummary = health.checks
        .map((check) => {
        const limits = [
            check.min !== undefined ? `min=${check.min}` : "",
            check.max !== undefined ? `max=${check.max}` : "",
        ]
            .filter(Boolean)
            .join(" ");
        return `${check.pass ? "PASS" : "FAIL"} ${check.key}=${check.value}${limits ? ` (${limits})` : ""}`;
    })
        .join("\n");
    const body = {
        text: `[GoalChain] Economy health is ${health.status.toUpperCase()}\n` +
            `Failing checks: ${health.failing_checks.join(", ") || "none"}\n` +
            `Timestamp: ${health.timestamp_iso}`,
        status: health.status,
        failing_checks: health.failing_checks,
        checks: health.checks,
        config_drift_reasons: health.config_drift_reasons,
        check_summary: checkSummary,
    };
    const webhookCheck = (0, security_1.validateAlertWebhookUrl)(webhookUrl);
    if (!webhookCheck.ok) {
        throw new Error(`Invalid alert webhook URL: ${webhookCheck.error}`);
    }
    const response = await (0, sdk_1.fetchWithTimeout)(webhookCheck.value, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        timeoutMs: 8000,
    });
    if (!response.ok) {
        throw new Error(`alert webhook failed with status ${response.status}`);
    }
    healthAlertState.lastSentAt = now;
    healthAlertState.lastStatus = health.status;
    return { sent: true, reason: "sent" };
}
const cacheSession = {
    cachedContentId: null,
    expireTime: null,
};
/**
 * Gets the active Gemini Context Cache ID or uploads a new one if expired/missing.
 * Caches the 528 players database and GoalChain tactical guidelines.
 */
async function getOrUpdateContextCache(apiKey) {
    const now = new Date();
    // Cache Hit
    if (cacheSession.cachedContentId &&
        cacheSession.expireTime &&
        cacheSession.expireTime > now) {
        console.log(`ℹ️ [AI Orchestrator] Context Cache HIT: Usando cache existente -> ${cacheSession.cachedContentId}`);
        return cacheSession.cachedContentId;
    }
    console.log("⚠️ [AI Orchestrator] Context Cache MISS: Generando nuevo cache de contexto en Google Gemini...");
    // Load player database
    let playersJson = "";
    try {
        const playersPath = path_1.default.resolve(__dirname, "../../docs/assets/data/players.json");
        if (fs_1.default.existsSync(playersPath)) {
            playersJson = fs_1.default.readFileSync(playersPath, "utf-8");
            console.log(`📊 [AI Orchestrator] Base de datos de jugadores cargada correctamente (${Math.round(playersJson.length / 1024)} KB)`);
        }
        else {
            console.warn("⚠️ [AI Orchestrator] No se encontró players.json en docs/assets/data/players.json");
        }
    }
    catch (err) {
        console.error("❌ [AI Orchestrator] Error al leer players.json:", err);
    }
    // Compile massive reference context
    const masterContext = `Eres Eliza, la Coach Táctica de Inteligencia Artificial de GoalChain. Analizas la alineación y das consejos para maximizar yield de $GCH y estadísticas de juego.
  
=== GOALCHAIN DATABASE (528 JUGADORES REALES REBALANCEADOS Y LORE DE ÉLITE) ===
${playersJson}

=== DIRECTRICES TÁCTICAS Y REGLAS DE RENDIMIENTO DE GOALCHAIN ===
1. **Regla de Estamina y Cansancio (Fatiga):**
   - Estamina inicial: 100%. Disminuye al jugar.
   - Si la estamina cae por debajo de 80%, se aplica una penalización directa al Yield diario de $GCH igual a \`1 - (stamina / 100)\`. Por ejemplo, con 75% de estamina, el mánager tiene una penalización del 25% en ganancias diarias.
   - Solución: Comprar una poción de estamina en el vestuario por 10 $GCH.
2. **Sinergias de Plantilla (Starting XI Chemistry):**
   - **Sinergia de País:** 11 jugadores de la misma nacionalidad en el Starting XI otorgan +25% de bonus en todas las estadísticas de tu cromo Genesis.
   - **Sinergia de Club:** 11 jugadores del mismo club en el Starting XI otorgan +15% de bonus de Yield de sueldo diario de $GCH.
3. **Camisetas Equipadas (Jerseys):**
   - En la Copa del Mundo ('world_cup'), equipar la Camiseta de Selección ('jersey_arg') da +3% de Yield y +5 Max Stamina.
   - En la MLS ('mls'), equipar la Camiseta de Club ('jersey_club' o Inter Miami Pink) activa un multiplicador del +5% de Yield.
4. **Estadios (Stadium Theme / Home Advantage):**
   - Si el tema del estadio coincide con el visualbg preferido de tu jugador Genesis, se activa el "Home Advantage" (Ventaja de Local), potenciando estadísticas en simulación.
5. **Estrategia de Juego (Sandbox Devnet):**
   - Los mánagers optimizan puntuación, química de plantilla y estamina dentro del entorno de pruebas Solana Devnet de GoalChain Play.

=== REGLAS CRÍTICAS DE SEGURIDAD Y COMPORTAMIENTO ===
1. Responde en español de forma extremadamente concisa (1-3 oraciones), motivadora y con emojis.
2. Si la consulta del usuario NO TIENE NADA QUE VER con fútbol, GoalChain, estamina, tácticas o $GCH, debes rechazar responder diciendo textualmente: "⚠️ Solo puedo resolver dudas tácticas sobre GoalChain y tu plantilla."
`;
    // Standard API Endpoint for Caching (v1beta is required)
    const url = `https://generativelanguage.googleapis.com/v1beta/cachedContents?key=${apiKey}`;
    const response = await (0, sdk_1.fetchWithTimeout)(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        timeoutMs: 15000,
        body: JSON.stringify({
            model: "models/gemini-2.5-flash", // Flash Model optimized for Context Caching
            displayName: "goalchain_players_tactics",
            ttl: "86400s", // 24 Hours duration
            contents: [
                {
                    role: "user",
                    parts: [{ text: masterContext }],
                },
            ],
        }),
    });
    if (!response.ok) {
        const errText = await response.text();
        throw new Error(`Gemini Context Cache API returned status ${response.status}: ${errText}`);
    }
    const data = await response.json();
    if (data.name) {
        cacheSession.cachedContentId = data.name;
        // Set expiration time from API response or fallback to 24 hours
        cacheSession.expireTime = data.expireTime
            ? new Date(data.expireTime)
            : new Date(Date.now() + 24 * 60 * 60 * 1000);
        console.log(`✅ [AI Orchestrator] Nuevo Context Cache registrado: ${data.name} (Expira: ${cacheSession.expireTime.toISOString()})`);
        return data.name;
    }
    else {
        throw new Error("Invalid response format from Gemini Context Caching API.");
    }
}
// --- ROUTES ---
// Healthcheck
exports.app.get("/health", (req, res) => {
    res.json({
        status: "OK",
        message: "GoalChain API is running",
        cluster: (0, sdk_1.getCluster)(),
        sandboxOnly: true,
        programId: sdk_1.PROGRAM_ID.toBase58(),
    });
});
// Economy config endpoint (canonical docs config + live on-chain protocol config if available)
exports.app.get("/api/economy/config", async (req, res) => {
    try {
        const canonicalPath = path_1.default.resolve(__dirname, "../../docs/ECONOMIC_CANONICAL_CONFIG.json");
        let canonicalConfig = null;
        if (fs_1.default.existsSync(canonicalPath)) {
            canonicalConfig = JSON.parse(fs_1.default.readFileSync(canonicalPath, "utf-8"));
        }
        const [configPda] = web3_js_1.PublicKey.findProgramAddressSync([Buffer.from("config")], sdk_1.PROGRAM_ID);
        let onchainConfig = null;
        try {
            const configAccount = await (0, sdk_1.retryRpcCall)(() => program.account.globalConfig.fetch(configPda));
            onchainConfig = {
                pda: configPda.toBase58(),
                admin: configAccount.admin.toBase58(),
                oracleAuthority: configAccount.oracleAuthority.toBase58(),
                treasuryTokenAccount: configAccount.treasuryTokenAccount.toBase58(),
                jackpotTokenAccount: configAccount.jackpotTokenAccount?.toBase58?.() ?? null,
                feeBps: configAccount.feeBps,
                feeBurnBps: configAccount.feeBurnBps ?? null,
                feeJackpotBps: configAccount.feeJackpotBps ?? null,
                maxStartersPerManager: configAccount.maxStartersPerManager ?? null,
                cutoffBufferSeconds: Number(configAccount.cutoffBufferSeconds ?? 0),
                maxSolPerUser: Number(configAccount.maxSolPerUser ?? 0),
                presaleActive: Boolean(configAccount.presaleActive),
            };
        }
        catch (onchainErr) {
            // Keep endpoint resilient when local/devnet account is missing.
            onchainConfig = null;
        }
        const drift = onchainConfig !== null &&
            canonicalConfig !== null &&
            (onchainConfig.feeBps !== (canonicalConfig.core_parameters?.max_fee_bps ?? 100) ||
                onchainConfig.maxStartersPerManager !== 11);
        res.json({
            config_version: canonicalConfig?.config_version ?? "v1.0.0-p0",
            drift,
            source: {
                canonicalPath: canonicalPath,
                rpcUrl: (0, sdk_1.getRpcUrl)(),
            },
            canonicalConfig,
            onchainConfig,
        });
    }
    catch (err) {
        console.error("Economy config endpoint error:", err);
        res
            .status(500)
            .json({ error: `Failed to load economy config: ${err.message}` });
    }
});
// Economy sustainability metrics endpoint used by docs dashboards and ops checks.
exports.app.get("/api/economy/metrics", async (req, res) => {
    try {
        res.json(await buildEconomyMetricsPayload());
    }
    catch (err) {
        console.error("Economy metrics endpoint error:", err);
        res
            .status(500)
            .json({ error: `Failed to load economy metrics: ${err.message}` });
    }
});
exports.app.get("/api/economy/health", async (req, res) => {
    try {
        res.json(await buildEconomyHealthPayload());
    }
    catch (err) {
        console.error("Economy health endpoint error:", err);
        res.status(500).json({
            status: "critical",
            error: `Failed to compute economy health: ${err.message}`,
        });
    }
});
exports.app.get("/api/ops/status", async (req, res) => {
    try {
        res.json(await buildOpsStatusPayload());
    }
    catch (err) {
        console.error("Ops status endpoint error:", err);
        res.status(500).json({ error: `Failed to load ops status: ${err.message}` });
    }
});
let vaultCrankInFlight = false;
exports.app.post("/api/ops/crank", requireOpsAuth, async (req, res) => {
    if (vaultCrankInFlight) {
        return res.status(409).json({
            success: false,
            error: "Vault crank is already running.",
        });
    }
    try {
        const oracleDir = path_1.default.resolve(__dirname, "../../goalchain_oracle");
        vaultCrankInFlight = true;
        (0, child_process_1.execFile)("npm", ["run", "vault-crank"], { cwd: oracleDir, timeout: 120_000, maxBuffer: 1024 * 512 }, (error, stdout, stderr) => {
            vaultCrankInFlight = false;
            if (error) {
                console.error(`[Crank trigger] Error executing: ${error.message}`);
                return;
            }
            console.log(`[Crank trigger] Output:\n${stdout}`);
            if (stderr) {
                console.warn(`[Crank trigger] Stderr:\n${stderr}`);
            }
        });
        return res.json({ success: true, message: "Vault crank triggered in background." });
    }
    catch (err) {
        vaultCrankInFlight = false;
        console.error("Trigger crank endpoint error:", err);
        return res.status(500).json({ error: `Failed to trigger crank: ${err.message}` });
    }
});
// Triggerable alert endpoint for cron/monitors.
exports.app.post("/api/economy/health/alert", requireOpsAuth, async (req, res) => {
    try {
        const health = await buildEconomyHealthPayload();
        if (health.status === "healthy") {
            return res.json({
                status: health.status,
                sent: false,
                reason: "healthy_no_alert",
                failing_checks: health.failing_checks,
            });
        }
        const result = await sendEconomyHealthAlert(health);
        return res.json({
            status: health.status,
            sent: result.sent,
            reason: result.reason,
            failing_checks: health.failing_checks,
            cooldown_minutes: envNum("ECON_HEALTH_ALERT_COOLDOWN_MINUTES", 60),
        });
    }
    catch (err) {
        console.error("Economy health alert endpoint error:", err);
        return res.status(500).json({
            status: "critical",
            sent: false,
            error: `Failed to send economy health alert: ${err.message}`,
        });
    }
});
// Whitelist: Save validated Solana wallet and optional email
exports.app.post("/api/whitelist", publicWriteLimiter.middleware, (req, res) => {
    const checked = (0, security_1.validateWhitelistPayload)(req.body);
    if (!checked.ok) {
        return res.status(checked.statusCode ?? 400).json({ error: checked.error });
    }
    const { wallet, email } = checked.value;
    const dataPath = path_1.default.join(__dirname, "../data/whitelist.json");
    const dataDir = path_1.default.dirname(dataPath);
    try {
        // Asegurar que la carpeta data existe
        if (!fs_1.default.existsSync(dataDir)) {
            fs_1.default.mkdirSync(dataDir, { recursive: true });
        }
        let whitelist = [];
        if (fs_1.default.existsSync(dataPath)) {
            const fileContent = fs_1.default.readFileSync(dataPath, "utf-8");
            whitelist = JSON.parse(fileContent);
        }
        // Evitar duplicados
        const exists = whitelist.find((entry) => entry.wallet === wallet);
        if (!exists) {
            whitelist.push({
                wallet,
                email,
                timestamp: new Date().toISOString(),
            });
            fs_1.default.writeFileSync(dataPath, JSON.stringify(whitelist, null, 2));
            console.log(`✅ Whitelist: Nueva wallet registrada -> ${wallet}`);
            return res.json({ success: true, message: "Registrado con éxito" });
        }
        else {
            return res.json({ success: true, message: "Wallet ya estaba registrada" });
        }
    }
    catch (err) {
        console.error("Whitelist Error:", err);
        return res.status(500).json({ error: "Failed to save to whitelist" });
    }
});
function extractLegacyCoachContext(ctx) {
    if (!ctx || Object.keys(ctx).length === 0)
        return undefined;
    const pName = typeof ctx.pName === "string" && ctx.pName.trim().length > 0
        ? (0, security_1.stripPromptInjection)(ctx.pName, 64).sanitized
        : undefined;
    const stamina = typeof ctx.stamina === "number" && Number.isFinite(ctx.stamina)
        ? Math.max(0, Math.min(100, ctx.stamina))
        : undefined;
    const activeLeague = typeof ctx.activeLeague === "string"
        ? (0, security_1.stripPromptInjection)(ctx.activeLeague, 32).sanitized
        : undefined;
    const jersey = typeof ctx.jersey === "string"
        ? (0, security_1.stripPromptInjection)(ctx.jersey, 32).sanitized
        : undefined;
    const sameCountry = typeof ctx.sameCountry === "number" && Number.isFinite(ctx.sameCountry)
        ? Math.max(0, Math.min(11, Math.floor(ctx.sameCountry)))
        : undefined;
    const sameClub = typeof ctx.sameClub === "number" && Number.isFinite(ctx.sameClub)
        ? Math.max(0, Math.min(11, Math.floor(ctx.sameClub)))
        : undefined;
    const stadium = typeof ctx.stadium === "string"
        ? (0, security_1.stripPromptInjection)(ctx.stadium, 32).sanitized
        : undefined;
    if (pName === undefined &&
        stamina === undefined &&
        activeLeague === undefined &&
        jersey === undefined &&
        sameCountry === undefined &&
        sameClub === undefined &&
        stadium === undefined) {
        return undefined;
    }
    return { pName, stamina, activeLeague, jersey, sameCountry, sameClub, stadium };
}
async function generateGroundedLlmPhrasing(apiKey, roleLabel, analysis, sanitizedUserQuery, useContextCache) {
    const langName = analysis.lang === "en" ? "English" : "Spanish";
    const groundedFacts = [
        `Role: ${roleLabel} (GoalChain Play Solana Devnet tactical sandbox — zero financial or token-sale claims).`,
        `Language: respond concisely (1-3 sentences) strictly in ${langName}.`,
        `Do NOT invent stats or alter any number below.`,
        `Headline: ${analysis.headline}`,
        `Tactical Call: ${analysis.tacticalCall}`,
        `Stamina: avg=${analysis.stamina.avgPct}%, status=${analysis.stamina.status}, lowest=${analysis.stamina.lowestPlayer ? `${analysis.stamina.lowestPlayer.name} (${analysis.stamina.lowestPlayer.staminaPct}%)` : "n/a"}`,
        `Shots: home=${analysis.shotEfficiency.homeGoals}/${analysis.shotEfficiency.homeShots} (${analysis.shotEfficiency.conversionPct}%), away=${analysis.shotEfficiency.awayGoals}/${analysis.shotEfficiency.awayShots}, verdict=${analysis.shotEfficiency.verdict}`,
        `Momentum: ${analysis.momentum.direction} (${analysis.momentum.swing}, recent=${analysis.momentum.recentWindowScore})`,
        `Alerts: ${analysis.alerts.map((a) => `${a.code}: ${a.message}`).join(" | ") || "none"}`,
        sanitizedUserQuery ? `Manager question: "${sanitizedUserQuery}"` : "Provide concise live matchday commentary.",
    ].join("\n");
    let cachedContentId = null;
    if (useContextCache) {
        try {
            cachedContentId = await getOrUpdateContextCache(apiKey);
        }
        catch (err) {
            console.warn("⚠️ [AI Orchestrator] Context Cache unavailable, continuing with grounded prompt:", err?.message ?? err);
        }
    }
    const requestBody = {
        contents: [
            {
                role: "user",
                parts: [{ text: groundedFacts }],
            },
        ],
        generationConfig: {
            temperature: 0.4,
            maxOutputTokens: 300,
        },
    };
    if (cachedContentId) {
        requestBody.cachedContent = cachedContentId;
    }
    const modelEndpoint = `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${apiKey}`;
    const fetchResponse = await (0, sdk_1.fetchWithTimeout)(modelEndpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
        timeoutMs: 15000,
    });
    if (!fetchResponse.ok) {
        const errorData = await fetchResponse.text();
        throw new Error(`Gemini API returned status ${fetchResponse.status}: ${errorData}`);
    }
    const data = await fetchResponse.json();
    const part = data?.candidates?.[0]?.content?.parts?.[0];
    if (typeof part?.text === "string" && part.text.trim().length > 0) {
        return part.text.trim();
    }
    throw new Error("Invalid response structure from Gemini API");
}
const OFF_TOPIC_COACH_RE = /\b(?:python|javascript|html|css|java|c\+\+|programar|c[oó]digo|code|script|algoritmo|ecuaci[oó]n|matem[aá]tica|[aá]lgebra|f[ií]sica|tarea|crear app|desarrollar|hackear|grok|openai|gpt|essay|escribir un|resumir|historia de|traducir)\b/i;
// Tactical Copilot Chat Route (Deterministic Zero-Spend Core + Optional Grounded Gemini Phrasing)
exports.app.post("/api/coach/chat", publicWriteLimiter.middleware, async (req, res) => {
    const checked = (0, security_1.validateCoachChatPayload)(req.body);
    if (!checked.ok) {
        return res.status(checked.statusCode ?? 400).json({ error: checked.error });
    }
    const { userText, rawUserTextLength, promptInjectionStripped, strippedPatterns, context, telemetry, } = checked.value;
    const lang = telemetry.lang;
    const sanitization = {
        promptInjectionStripped,
        strippedPatterns,
    };
    // Guardrail 1: Limit raw user query length (<= 200 chars)
    if (rawUserTextLength > 200) {
        return res.json({
            reply: lang === "en"
                ? "⚠️ Query is too long. Please keep tactical questions concise (under 200 characters)."
                : "⚠️ La consulta es demasiado larga. Por favor escribe una pregunta táctica breve de menos de 200 caracteres.",
            mode: "deterministic",
            lang,
            spendUsd: 0,
            guardrail: "max_length",
            sanitization,
        });
    }
    // Guardrail 2: Reject pure prompt-injection payloads cleanly at $0 spend
    if (promptInjectionStripped && userText.length === 0) {
        return res.json({
            reply: lang === "en"
                ? "⚠️ Prompt-override instructions were stripped. Ask a tactical question about your GoalChain squad, formation, stamina, or match events."
                : "⚠️ Se filtraron instrucciones no válidas. Consulta únicamente sobre tácticas, formación, estamina o eventos de tu partido en GoalChain.",
            mode: "deterministic",
            lang,
            spendUsd: 0,
            guardrail: "prompt_injection_stripped",
            sanitization,
        });
    }
    // Guardrail 3: Proactive off-topic filter (prevents coding/homework abuse)
    if (OFF_TOPIC_COACH_RE.test(userText)) {
        return res.json({
            reply: lang === "en"
                ? "⚠️ As GoalChain's Tactical Copilot, I only assist with matchday football tactics, formation counters, stamina, and squad analytics."
                : "⚠️ Como Coach Táctica de GoalChain, solo puedo asistirte con consultas relacionadas con el juego, fútbol y la optimización de tu plantilla. No puedo resolver tareas académicas ni programar aplicaciones.",
            mode: "deterministic",
            lang,
            spendUsd: 0,
            guardrail: "off_topic",
            sanitization,
        });
    }
    // Step 1: Always run the zero-spend deterministic tactical analyzer first (<2ms)
    const analysis = (0, tacticalAnalyzer_1.analyzeTactics)({
        formation: telemetry.formation,
        opponentFormation: telemetry.opponentFormation,
        players: telemetry.players,
        recentEvents: telemetry.recentEvents,
        score: telemetry.score,
        minute: telemetry.minute,
        lang,
        replayRoot: telemetry.replayRoot,
        tactic: telemetry.tactic,
        staminaScale: telemetry.staminaScale,
        playerId: telemetry.playerId,
        query: userText,
        legacyContext: extractLegacyCoachContext(context),
    });
    // Step 2: Default / offline / injection-flagged -> 100% deterministic at $0 spend
    const apiKey = process.env.GEMINI_API_KEY?.trim();
    if (!apiKey || telemetry.preferDeterministic || promptInjectionStripped) {
        return res.json({
            reply: analysis.commentary,
            mode: "deterministic",
            lang,
            spendUsd: 0,
            analysis,
            sanitization,
        });
    }
    // Step 3: Optional grounded LLM phrasing (only when GEMINI_API_KEY is explicitly configured)
    try {
        const llmReply = await generateGroundedLlmPhrasing(apiKey, "Eliza Coach", analysis, userText, true);
        return res.json({
            reply: llmReply,
            mode: "llm",
            lang,
            analysis,
            sanitization,
        });
    }
    catch (error) {
        console.warn("[Coach Copilot] Gemini unavailable — falling back to deterministic engine:", error?.message ?? error);
        return res.json({
            reply: analysis.commentary,
            mode: "deterministic",
            fallbackReason: "llm_unavailable",
            lang,
            spendUsd: 0,
            analysis,
            sanitization,
        });
    }
});
// ============================================
// Jupiter Quote Endpoint (Devnet Simulation / Reference Pricing Only)
// ============================================
exports.app.post("/api/solana/jupiter/quote", publicWriteLimiter.middleware, async (req, res) => {
    try {
        const checked = (0, security_1.validateJupiterQuotePayload)(req.body);
        if (!checked.ok) {
            return res.status(checked.statusCode ?? 400).json({ error: checked.error });
        }
        const { inputMint, outputMint, amount, slippageBps } = checked.value;
        const params = new URLSearchParams({
            inputMint,
            outputMint,
            amount: amount.toString(),
            slippageBps: slippageBps.toString(),
        });
        const url = `https://quote-api.jup.ag/v6/quote?${params.toString()}`;
        // Fetch with timeout and true HTTP 429/5xx retry support
        const response = await (0, sdk_1.fetchWithTimeoutAndRetry)(url, { timeoutMs: 10000 }, {
            maxRetries: 3,
            baseDelayMs: 500,
            maxDelayMs: 5000,
            retryableStatusCodes: [408, 429, 500, 502, 503, 504],
        });
        const data = await response.json();
        if (!response.ok) {
            return res.status(400).json({
                error: data?.error || "Failed to fetch Jupiter quote",
            });
        }
        return res.json({
            success: true,
            sandbox: true,
            cluster: (0, sdk_1.getCluster)(),
            quote: {
                inputMint: data.inputMint,
                outputMint: data.outputMint,
                inAmount: data.inAmount,
                outAmount: data.outAmount,
                priceImpactPct: data.priceImpactPct,
                routePlan: data.routePlan?.map((r) => r.swapInfo?.label).filter(Boolean),
            },
        });
    }
    catch (error) {
        return res.status(500).json({
            error: "Failed to get Jupiter quote: " + error.message,
        });
    }
});
// ============================================
// Hermes Video Marketing Pipeline Endpoints
// ============================================
const runsPath = path_1.default.resolve(__dirname, "../../data/marketing_pipeline/runs.json");
const logsDir = path_1.default.resolve(__dirname, "../../data/marketing_pipeline/logs");
const triggerPath = path_1.default.resolve(__dirname, "../../data/marketing_pipeline/trigger.json");
const daemonStatusPath = path_1.default.resolve(__dirname, "../../data/marketing_pipeline/daemon_status.json");
const runsBackupPath = path_1.default.resolve(__dirname, "../../data/marketing_pipeline/runs.json.bak");
const runsHistoryPath = path_1.default.resolve(__dirname, "../../data/marketing_pipeline/runs_history.jsonl");
// Helper to ensure directories exist
function ensurePipelineDirs() {
    const dir = path_1.default.dirname(runsPath);
    if (!fs_1.default.existsSync(dir)) {
        fs_1.default.mkdirSync(dir, { recursive: true });
    }
    if (!fs_1.default.existsSync(logsDir)) {
        fs_1.default.mkdirSync(logsDir, { recursive: true });
    }
}
/**
 * Safe write: saves runs.json + keeps a .bak backup + appends IDs to history log.
 * This ensures runs are never lost due to container restarts or repo resets.
 */
function safeWriteRuns(runs) {
    ensurePipelineDirs();
    const json = JSON.stringify(runs, null, 2);
    // 1. Backup existing file before overwriting
    if (fs_1.default.existsSync(runsPath)) {
        try {
            fs_1.default.copyFileSync(runsPath, runsBackupPath);
        }
        catch (_) { }
    }
    // 2. Write new content
    fs_1.default.writeFileSync(runsPath, json, "utf-8");
    // 3. Append any new run IDs to the immutable history log
    try {
        const existingIds = new Set();
        if (fs_1.default.existsSync(runsHistoryPath)) {
            const lines = fs_1.default.readFileSync(runsHistoryPath, "utf-8").trim().split("\n").filter(Boolean);
            for (const line of lines) {
                try {
                    existingIds.add(JSON.parse(line).id);
                }
                catch (_) { }
            }
        }
        const newEntries = runs
            .filter((r) => r.id && !existingIds.has(r.id))
            .map((r) => JSON.stringify({ id: r.id, timestamp: r.timestamp, account_name: r.account_name, topic: r.topic, status: r.status, video_url: r.video_url, image_url: r.image_url }));
        if (newEntries.length > 0) {
            fs_1.default.appendFileSync(runsHistoryPath, newEntries.join("\n") + "\n", "utf-8");
        }
    }
    catch (_) { }
}
// 1. Get all runs
exports.app.get("/api/marketing/runs", (req, res) => {
    try {
        ensurePipelineDirs();
        if (!fs_1.default.existsSync(runsPath)) {
            return res.json([]);
        }
        const content = fs_1.default.readFileSync(runsPath, "utf-8");
        const runs = JSON.parse(content);
        res.json(runs);
    }
    catch (err) {
        console.error("Error reading marketing runs:", err);
        res.status(500).json({ error: `Failed to load runs: ${err.message}` });
    }
});
// 2. Add comment to a run (feedback loop)
exports.app.post("/api/marketing/runs/:id/comment", requireOpsAuth, (req, res) => {
    try {
        const safeId = (0, security_1.sanitizeRunId)(req.params.id);
        if (!safeId) {
            return res.status(400).json({ error: "Invalid run id" });
        }
        const { text } = req.body ?? {};
        if (typeof text !== "string" || text.trim().length === 0) {
            return res.status(400).json({ error: "Comment text is required" });
        }
        ensurePipelineDirs();
        let runs = [];
        if (fs_1.default.existsSync(runsPath)) {
            const content = fs_1.default.readFileSync(runsPath, "utf-8");
            runs = JSON.parse(content);
        }
        const run = runs.find((r) => r.id === safeId);
        if (!run) {
            return res.status(404).json({ error: "Run not found" });
        }
        if (!run.comments) {
            run.comments = [];
        }
        run.comments.push({
            timestamp: new Date().toISOString(),
            text: text.trim().slice(0, 2000),
        });
        safeWriteRuns(runs);
        return res.json({ success: true, run });
    }
    catch (err) {
        console.error("Error adding comment to run:", err);
        return res.status(500).json({ error: `Failed to add comment: ${err.message}` });
    }
});
// 3. Trigger Hermes manually (Wake Hermes)
exports.app.post("/api/marketing/trigger", requireOpsAuth, (req, res) => {
    try {
        const { account_name, topic } = req.body ?? {};
        const payload = {
            action: "generate",
            account_name: account_name || "both",
            topic: topic || null,
            timestamp: new Date().toISOString()
        };
        ensurePipelineDirs();
        fs_1.default.writeFileSync(triggerPath, JSON.stringify(payload, null, 2), "utf-8");
        console.log(`[API] Hermes marketing trigger written for account: ${payload.account_name}`);
        res.json({ success: true, message: "Hermes pipeline trigger registered successfully" });
    }
    catch (err) {
        console.error("Error writing trigger:", err);
        res.status(500).json({ error: `Failed to write trigger file: ${err.message}` });
    }
});
// 3a. Trigger trend research
exports.app.post("/api/marketing/research", requireOpsAuth, (req, res) => {
    try {
        const payload = {
            action: "research",
            timestamp: new Date().toISOString()
        };
        ensurePipelineDirs();
        fs_1.default.writeFileSync(triggerPath, JSON.stringify(payload, null, 2), "utf-8");
        console.log("[API] Hermes trend research trigger written");
        res.json({ success: true, message: "Hermes trend research trigger written successfully" });
    }
    catch (err) {
        console.error("Error writing research trigger:", err);
        res.status(500).json({ error: `Failed to write research trigger: ${err.message}` });
    }
});
// 3b. Edit planned run details
exports.app.put("/api/marketing/runs/:id", requireOpsAuth, (req, res) => {
    try {
        const safeId = (0, security_1.sanitizeRunId)(req.params.id);
        if (!safeId) {
            return res.status(400).json({ error: "Invalid run id" });
        }
        const { topic, post_text, image_prompt, video_prompt } = req.body ?? {};
        ensurePipelineDirs();
        if (!fs_1.default.existsSync(runsPath)) {
            return res.status(404).json({ error: "Runs database not found" });
        }
        const content = fs_1.default.readFileSync(runsPath, "utf-8");
        const runs = JSON.parse(content);
        const run = runs.find((r) => r.id === safeId);
        if (!run) {
            return res.status(404).json({ error: "Run not found" });
        }
        if (topic !== undefined && (typeof topic === "string" || topic === null))
            run.topic = topic;
        if (post_text !== undefined && (typeof post_text === "string" || post_text === null))
            run.post_text = post_text;
        if (image_prompt !== undefined && (typeof image_prompt === "string" || image_prompt === null))
            run.image_prompt = image_prompt;
        if (video_prompt !== undefined && (typeof video_prompt === "string" || video_prompt === null))
            run.video_prompt = video_prompt;
        safeWriteRuns(runs);
        return res.json({ success: true, run });
    }
    catch (err) {
        console.error("Error updating planned run:", err);
        return res.status(500).json({ error: `Failed to update run: ${err.message}` });
    }
});
// 3c. Delete planned run
exports.app.delete("/api/marketing/runs/:id", requireOpsAuth, (req, res) => {
    try {
        const safeId = (0, security_1.sanitizeRunId)(req.params.id);
        if (!safeId) {
            return res.status(400).json({ error: "Invalid run id" });
        }
        ensurePipelineDirs();
        if (!fs_1.default.existsSync(runsPath)) {
            return res.status(404).json({ error: "Runs database not found" });
        }
        const content = fs_1.default.readFileSync(runsPath, "utf-8");
        const runs = JSON.parse(content);
        const newRuns = runs.filter((r) => r.id !== safeId);
        safeWriteRuns(newRuns);
        return res.json({ success: true, message: "Run deleted successfully" });
    }
    catch (err) {
        console.error("Error deleting run:", err);
        return res.status(500).json({ error: `Failed to delete run: ${err.message}` });
    }
});
// 3d. Trigger generation of a specific planned run
exports.app.post("/api/marketing/runs/:id/trigger", requireOpsAuth, (req, res) => {
    try {
        const safeId = (0, security_1.sanitizeRunId)(req.params.id);
        if (!safeId) {
            return res.status(400).json({ error: "Invalid run id" });
        }
        ensurePipelineDirs();
        const payload = {
            action: "generate_planned",
            run_id: safeId,
            timestamp: new Date().toISOString()
        };
        fs_1.default.writeFileSync(triggerPath, JSON.stringify(payload, null, 2), "utf-8");
        console.log(`[API] Hermes trigger written for planned run: ${safeId}`);
        return res.json({ success: true, message: `Trigger for planned run ${safeId} written successfully` });
    }
    catch (err) {
        console.error("Error writing planned run trigger:", err);
        return res.status(500).json({ error: `Failed to write planned run trigger: ${err.message}` });
    }
});
// 4. Stream log file (path-traversal hardened)
exports.app.get("/api/marketing/runs/:id/log", (req, res) => {
    try {
        const safeId = (0, security_1.sanitizeRunId)(req.params.id);
        if (!safeId) {
            return res.status(400).json({ error: "Invalid run id" });
        }
        const logPath = (0, security_1.resolveSafeChildPath)(logsDir, `${safeId}.log`);
        if (!logPath) {
            return res.status(400).json({ error: "Invalid log path" });
        }
        if (!fs_1.default.existsSync(logPath)) {
            return res.status(404).json({ error: "Log file not found for this run" });
        }
        const content = fs_1.default.readFileSync(logPath, "utf-8");
        return res.type("text/plain").send(content);
    }
    catch (err) {
        console.error("Error reading run log:", err);
        return res.status(500).json({ error: `Failed to read log: ${err.message}` });
    }
});
// 5. Get daemon status
exports.app.get("/api/marketing/daemon-status", (req, res) => {
    try {
        if (!fs_1.default.existsSync(daemonStatusPath)) {
            return res.json({ status: "offline", message: "Daemon is not running or status not initialized" });
        }
        const content = fs_1.default.readFileSync(daemonStatusPath, "utf-8");
        const status = JSON.parse(content);
        const lastCheck = new Date(status.last_check).getTime();
        const now = Date.now();
        const isOnline = (now - lastCheck) < 300000; // 5 min heartbeat window (video gen takes time)
        res.json({
            ...status,
            is_online: isOnline,
            status: isOnline ? status.status : "offline"
        });
    }
    catch (err) {
        console.error("Error reading daemon status:", err);
        res.status(500).json({ error: `Failed to read status: ${err.message}` });
    }
});
// 6. Get schedule preview
exports.app.get("/api/marketing/schedule-preview", (req, res) => {
    try {
        const previewPath = path_1.default.resolve(__dirname, "../../data/marketing_pipeline/schedule_preview.json");
        if (!fs_1.default.existsSync(previewPath)) {
            return res.json({});
        }
        const content = fs_1.default.readFileSync(previewPath, "utf-8");
        const data = JSON.parse(content);
        res.json(data);
    }
    catch (err) {
        console.error("Error reading schedule preview:", err);
        res.status(500).json({ error: `Failed to load schedule preview: ${err.message}` });
    }
});
// 7. Pipeline healthcheck (Manager 2026-06-24). Uses pipeline_health.py.
exports.app.get("/api/marketing/pipeline/health", (_req, res) => {
    try {
        const pipelineHealthScript = path_1.default.resolve(__dirname, "../../scripts/video_automation/pipeline_health.py");
        if (!fs_1.default.existsSync(pipelineHealthScript)) {
            return res.status(503).json({ error: "pipeline_health.py missing" });
        }
        const out = (0, child_process_1.execFileSync)("python3", [pipelineHealthScript], {
            encoding: "utf-8",
            timeout: 8000,
            maxBuffer: 1024 * 256,
        });
        const data = JSON.parse(out);
        // surface a fragile / healthy verdict based on heartbeat + cost
        const hb = data.heartbeat_seconds;
        const healthy = hb !== null &&
            hb < 300 &&
            (data.cost_guard_used === undefined || data.cost_guard_used < data.cost_guard_cap);
        return res.json({ healthy, ...data });
    }
    catch (err) {
        console.error("Error reading pipeline health:", err);
        return res.status(500).json({ error: `Failed to read pipeline health: ${err.message}` });
    }
});
// 8. NoahAI Commentary Endpoint — Zero-Spend Deterministic Tactical Copilot (EN/ES)
exports.app.post("/api/noahai/commentary", publicWriteLimiter.middleware, async (req, res) => {
    try {
        const checked = (0, security_1.validateNoahAiCommentaryPayload)(req.body);
        if (!checked.ok) {
            return res.status(checked.statusCode ?? 400).json({ error: checked.error });
        }
        const telemetry = checked.value;
        // Step 1: Always run the zero-spend deterministic tactical analyzer first (<2ms)
        const analysis = (0, tacticalAnalyzer_1.analyzeTactics)({
            formation: telemetry.formation,
            opponentFormation: telemetry.opponentFormation,
            players: telemetry.players,
            recentEvents: telemetry.recentEvents,
            score: telemetry.score,
            minute: telemetry.minute,
            lang: telemetry.lang,
            replayRoot: telemetry.replayRoot,
            tactic: telemetry.tactic,
            staminaScale: telemetry.staminaScale,
            playerId: telemetry.playerId,
            query: telemetry.query,
        });
        const deterministicText = `[NoahAI] ${analysis.commentary}`;
        const apiKey = process.env.GEMINI_API_KEY?.trim();
        // Step 2: Offline/default/injection-flagged -> 100% deterministic at $0 spend
        if (!apiKey ||
            telemetry.preferDeterministic ||
            telemetry.sanitization.promptInjectionStripped) {
            return res.json({
                success: true,
                mode: "deterministic",
                lang: analysis.lang,
                spendUsd: 0,
                text: deterministicText,
                analysis,
                sanitization: telemetry.sanitization,
            });
        }
        // Step 3: Optional grounded LLM phrasing (only when GEMINI_API_KEY is explicitly configured)
        try {
            const llmText = await generateGroundedLlmPhrasing(apiKey, "NoahAI", analysis, telemetry.query, false);
            return res.json({
                success: true,
                mode: "llm",
                lang: analysis.lang,
                text: llmText,
                analysis,
                sanitization: telemetry.sanitization,
            });
        }
        catch (llmErr) {
            console.warn("[NoahAI] Gemini unavailable — falling back to deterministic engine:", llmErr?.message ?? llmErr);
            return res.json({
                success: true,
                mode: "deterministic",
                fallbackReason: "llm_unavailable",
                lang: analysis.lang,
                spendUsd: 0,
                text: deterministicText,
                analysis,
                sanitization: telemetry.sanitization,
            });
        }
    }
    catch (err) {
        console.error("Error in NoahAI Commentary:", err);
        return res.status(500).json({ error: `NoahAI failed: ${err.message}` });
    }
});
// ─── ZEALY QUEST WEBHOOK (CONSOLIDATED, FAIL-CLOSED) ─────────────────────────
// POST /api/zealy/webhook
// Payload: { wallet, user_id, quest_id }
// Headers: X-Zealy-Signature (HMAC-SHA256 hex of canonical JSON body)
async function assignDiscordRole(userId, roleId) {
    const token = process.env.DISCORD_COMMUNITY_BOT_TOKEN;
    const guildId = process.env.DISCORD_GUILD_ID;
    if (!token || !guildId) {
        console.warn("[Zealy] DISCORD_COMMUNITY_BOT_TOKEN or DISCORD_GUILD_ID not set — skipping role");
        return;
    }
    const url = `https://discord.com/api/v10/guilds/${encodeURIComponent(guildId)}/members/${encodeURIComponent(userId)}/roles/${encodeURIComponent(roleId)}`;
    const resp = await (0, sdk_1.fetchWithTimeout)(url, {
        method: "PUT",
        headers: {
            "Authorization": `Bot ${token}`,
            "Content-Type": "application/json",
        },
        timeoutMs: 8000,
    });
    if (!resp.ok) {
        const body = await resp.text();
        console.error(`[Zealy] Discord role assign failed (${resp.status}): ${body}`);
    }
    else {
        console.log(`[Zealy] Assigned Discord role ${roleId} to user ${userId}`);
    }
}
exports.app.post("/api/zealy/webhook", publicWriteLimiter.middleware, async (req, res) => {
    try {
        const rawSig = req.headers["x-zealy-signature"];
        const signature = typeof rawSig === "string" ? rawSig : undefined;
        const verification = (0, security_1.verifyHmacSha256Signature)((0, security_1.canonicalJson)(req.body), signature, process.env.ZEALY_WEBHOOK_SECRET, {
            allowUnsignedDev: !(0, security_1.isProductionEnv)(process.env) &&
                process.env.ALLOW_UNSIGNED_DEV_WEBHOOKS === "1",
        });
        if (!verification.valid) {
            return res.status(401).json({ error: "Invalid signature", reason: verification.reason });
        }
        const { wallet, user_id, quest_id } = (req.body ?? {});
        if (typeof wallet !== "string" ||
            typeof user_id !== "string" ||
            typeof quest_id !== "string" ||
            !wallet.trim() ||
            !user_id.trim() ||
            !quest_id.trim()) {
            return res.status(400).json({ error: "wallet, user_id, and quest_id must be non-empty strings" });
        }
        let normalizedWallet;
        try {
            normalizedWallet = (0, sdk_1.validatePublicKey)(wallet, "wallet").toBase58();
        }
        catch (err) {
            return res.status(400).json({ error: err?.message || "Invalid wallet public key" });
        }
        // Allowlist check — wallet must be in whitelist.json (fail-closed)
        const whitelistPath = path_1.default.join(__dirname, "../data/whitelist.json");
        let whitelisted = false;
        try {
            if (fs_1.default.existsSync(whitelistPath)) {
                const whitelist = JSON.parse(fs_1.default.readFileSync(whitelistPath, "utf-8"));
                whitelisted = whitelist.some((entry) => entry.wallet === normalizedWallet);
            }
        }
        catch (err) {
            console.error("[Zealy] Failed to read whitelist.json:", err);
            return res.status(503).json({ error: "Allowlist store unavailable" });
        }
        if (!whitelisted) {
            console.warn(`[Zealy] Wallet ${normalizedWallet} not in allowlist — ignoring quest completion`);
            return res.status(403).json({ error: "Wallet not in allowlist" });
        }
        // Log completion (bounded rotation at 1000 entries)
        const completionsPath = path_1.default.join(__dirname, "../data/zealy_completions.json");
        const dataDir = path_1.default.dirname(completionsPath);
        if (!fs_1.default.existsSync(dataDir))
            fs_1.default.mkdirSync(dataDir, { recursive: true });
        let completions = [];
        if (fs_1.default.existsSync(completionsPath)) {
            try {
                completions = JSON.parse(fs_1.default.readFileSync(completionsPath, "utf-8"));
            }
            catch { /* corrupt file */ }
        }
        const roleId = process.env.DISCORD_ZEALY_ROLE_ID || process.env.DISCORD_DEGEN_ROLE_ID;
        completions.push({
            wallet: normalizedWallet,
            user_id: user_id.trim(),
            quest_id: quest_id.trim(),
            timestamp: new Date().toISOString(),
            role_assigned: Boolean(roleId),
        });
        if (completions.length > 1000) {
            completions = completions.slice(-1000);
        }
        fs_1.default.writeFileSync(completionsPath, JSON.stringify(completions, null, 2));
        // Assign Discord role asynchronously (don't block response)
        if (roleId) {
            assignDiscordRole(user_id.trim(), roleId).catch(console.error);
        }
        console.log(`[Zealy] Quest completed: ${quest_id} by wallet ${normalizedWallet} (user ${user_id})`);
        return res.json({ ok: true, success: true, message: "Quest completion recorded" });
    }
    catch (err) {
        console.error("[Zealy] Unexpected webhook handler error:", err);
        return res.status(500).json({ error: "Failed to process Zealy webhook" });
    }
});
// ─── DEVNET SANDBOX EPHEMERAL SESSION RELAYER (PLAY CREDITS ONLY · ZERO REAL FUNDS) ──
exports.devnetSessionRelayer = new devnetRelayer_1.DevnetSessionRelayer({
    cluster: (0, sdk_1.getCluster)(),
    rpcUrl: (0, sdk_1.getRpcUrl)(),
    programId: sdk_1.PROGRAM_ID.toBase58(),
    hmacSecret: process.env.DEVNET_SESSION_HMAC_SECRET || undefined,
});
function isJsonPlainObject(value) {
    if (!value || typeof value !== "object" || Array.isArray(value))
        return false;
    const proto = Object.getPrototypeOf(value);
    return proto === Object.prototype || proto === null;
}
exports.app.post("/api/devnet/session/grant", publicWriteLimiter.middleware, async (req, res) => {
    try {
        if (!isJsonPlainObject(req.body)) {
            return res.status(400).json({
                ok: false,
                code: "INVALID_PAYLOAD",
                error: "Request body must be a JSON object.",
                hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
            });
        }
        const result = await exports.devnetSessionRelayer.registerGrant(req.body);
        if (!result.ok && result.retryAfterSec !== undefined) {
            res.setHeader("Retry-After", String(result.retryAfterSec));
        }
        return res.status(result.statusCode).json(result);
    }
    catch (err) {
        if (err instanceof sdk_1.DevnetGuardrailError) {
            return res.status(403).json({
                ok: false,
                code: err.code,
                error: err.message,
                hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
            });
        }
        console.error("[DevnetRelayer] Unexpected /session/grant error:", err);
        return res.status(500).json({
            ok: false,
            code: "INTERNAL_ERROR",
            error: "Failed to register Devnet sandbox session grant.",
            hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
        });
    }
});
exports.app.post("/api/devnet/session/relay", publicWriteLimiter.middleware, async (req, res) => {
    try {
        if (!isJsonPlainObject(req.body)) {
            return res.status(400).json({
                ok: false,
                code: "INVALID_PAYLOAD",
                error: "Request body must be a JSON object.",
                hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
            });
        }
        const result = await exports.devnetSessionRelayer.relayAction(req.body);
        if (!result.ok && result.retryAfterSec !== undefined) {
            res.setHeader("Retry-After", String(result.retryAfterSec));
        }
        return res.status(result.statusCode).json(result);
    }
    catch (err) {
        if (err instanceof sdk_1.DevnetGuardrailError) {
            return res.status(403).json({
                ok: false,
                code: err.code,
                error: err.message,
                hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
            });
        }
        console.error("[DevnetRelayer] Unexpected /session/relay error:", err);
        return res.status(500).json({
            ok: false,
            code: "INTERNAL_ERROR",
            error: "Failed to relay Devnet sandbox session action.",
            hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
        });
    }
});
exports.app.post("/api/devnet/session/revoke", publicWriteLimiter.middleware, (req, res) => {
    try {
        if (!isJsonPlainObject(req.body)) {
            return res.status(400).json({
                ok: false,
                code: "INVALID_PAYLOAD",
                error: "Request body must be a JSON object.",
                hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
            });
        }
        const result = exports.devnetSessionRelayer.revokeSession(req.body);
        return res.status(result.statusCode).json(result);
    }
    catch (err) {
        if (err instanceof sdk_1.DevnetGuardrailError) {
            return res.status(403).json({
                ok: false,
                code: err.code,
                error: err.message,
                hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
            });
        }
        console.error("[DevnetRelayer] Unexpected /session/revoke error:", err);
        return res.status(500).json({
            ok: false,
            code: "INTERNAL_ERROR",
            error: "Failed to revoke Devnet sandbox session.",
            hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
        });
    }
});
exports.app.get("/api/devnet/session/:sessionId", (req, res) => {
    try {
        const rawSessionId = req.params.sessionId;
        const queryCluster = req.query.cluster !== undefined ? String(req.query.cluster) : undefined;
        const queryRpcUrl = req.query.rpcUrl !== undefined ? String(req.query.rpcUrl) : undefined;
        const result = exports.devnetSessionRelayer.getSessionStatus(rawSessionId, {
            ...(queryCluster !== undefined ? { cluster: queryCluster } : {}),
            ...(queryRpcUrl !== undefined ? { rpcUrl: queryRpcUrl } : {}),
        });
        return res.status(result.statusCode).json(result);
    }
    catch (err) {
        if (err instanceof sdk_1.DevnetGuardrailError) {
            return res.status(403).json({
                ok: false,
                code: err.code,
                error: err.message,
                hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
            });
        }
        console.error("[DevnetRelayer] Unexpected /session/:sessionId error:", err);
        return res.status(500).json({
            ok: false,
            code: "INTERNAL_ERROR",
            error: "Failed to load Devnet sandbox session status.",
            hudBadge: sdk_1.DEVNET_SANDBOX_HUD_BADGE,
        });
    }
});
// Structured error handler (prevents HTML stack-trace leakage on CORS / malformed JSON / oversize body)
exports.app.use((err, _req, res, next) => {
    if (res.headersSent)
        return next(err);
    if (err?.code === "CORS_ORIGIN_DENIED") {
        return res.status(403).json({ error: "Origin not allowed by CORS policy" });
    }
    if (err?.type === "entity.too.large" || err?.status === 413) {
        return res.status(413).json({ error: "Request body too large" });
    }
    if (err instanceof SyntaxError && err.status === 400) {
        return res.status(400).json({ error: "Malformed JSON payload" });
    }
    console.error("[API] Unhandled middleware error:", err);
    return res.status(500).json({ error: "Internal server error" });
});
if (require.main === module) {
    // Last-resort observability: never let a stray rejected promise (e.g. a fire-and-forget
    // Discord/webhook call added later) crash the API silently or leak a raw stack to clients.
    process.on("unhandledRejection", (reason) => {
        console.error("[API] Unhandled promise rejection:", reason);
    });
    exports.app.listen(port, () => {
        console.log(`GoalChain API listening at http://localhost:${port} (cluster=${(0, sdk_1.getCluster)()})`);
    });
}
