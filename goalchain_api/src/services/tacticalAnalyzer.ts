/**
 * Zero-Spend Deterministic Tactical Copilot (`<2ms`, EN/ES)
 * ---------------------------------------------------------
 * Pure TypeScript matchday rule engine for GoalChain Play (Solana Devnet sandbox).
 * Analyzes `{ formation, players[], recentEvents[], score, minute, lang, replayRoot }`
 * with 100% deterministic outputs, grounded event/player citations, and $0 LLM spend.
 */

import { isValidReplayRoot } from "@goalchain/sdk";

export type SupportedLang = "en" | "es";
export type TacticalPosture = "normal" | "defense_total" | "attack_total";
export type MatchPhase = "opening" | "midgame" | "late" | "crunch";

export interface TacticalPlayerInput {
  playerId: string;
  name: string;
  stamina: number;
  maxStamina?: number;
  speed?: number;
  shotPower?: number;
  role?: string;
  position?: string;
  isEliminated?: boolean;
}

export interface TacticalEventInput {
  id: number;
  minute: number;
  second?: number;
  tick?: number;
  type: string;
  team: "home" | "away";
  playerId?: string;
  playerName?: string;
}

export interface LegacyCoachContextInput {
  pName?: string;
  stamina?: number;
  activeLeague?: string;
  jersey?: string;
  sameCountry?: number;
  sameClub?: number;
  stadium?: string;
}

export interface TacticalAnalysisInput {
  formation?: string;
  opponentFormation?: string;
  players?: readonly TacticalPlayerInput[];
  recentEvents?: readonly TacticalEventInput[];
  score?: { home: number; away: number };
  minute?: number;
  lang?: SupportedLang;
  replayRoot?: string | null;
  tactic?: TacticalPosture;
  staminaScale?: 100 | 255;
  playerId?: string;
  query?: string;
  legacyContext?: LegacyCoachContextInput;
}

export interface CitedPlayer {
  playerId: string;
  name: string;
  staminaPct: number;
  role?: string;
}

export interface CitedEvent {
  id: number;
  minute: number;
  type: string;
  team: "home" | "away";
  playerId?: string;
}

export interface TacticalAlert {
  code:
    | "STAMINA_CRITICAL"
    | "STAMINA_FATIGUE"
    | "LOW_SHOT_EFFICIENCY"
    | "UNDER_SIEGE"
    | "MOMENTUM_NEGATIVE_SWING"
    | "MOMENTUM_POSITIVE_SWING"
    | "RED_CARD_SHORT_HANDED"
    | "SYNERGY_OPPORTUNITY"
    | "REPLAY_PROOF_UNBOUND";
  severity: "info" | "warn" | "critical";
  message: string;
}

export interface StaminaDiagnostics {
  avgPct: number;
  minPct: number;
  maxPct: number;
  activeCount: number;
  criticalCount: number;
  fatiguedCount: number;
  drainPerMinute: number;
  projectedMinute90Pct: number;
  lowestPlayer: CitedPlayer | null;
  fatiguedPlayers: CitedPlayer[];
  status: "optimal" | "moderate_drain" | "high_drain" | "critical";
}

export interface ShotEfficiencyDiagnostics {
  homeShots: number;
  awayShots: number;
  homeGoals: number;
  awayGoals: number;
  homeSaves: number;
  awaySaves: number;
  homeCorners: number;
  awayCorners: number;
  homeFouls: number;
  awayFouls: number;
  homeYellowCards: number;
  homeRedCards: number;
  conversionPct: number;
  awayConversionPct: number;
  opponentSaveRatePct: number;
  shotSharePct: number;
  verdict: "clinical" | "balanced" | "wasteful" | "under_siege" | "no_shots";
}

export interface MomentumDiagnostics {
  score: number;
  recentWindowScore: number;
  earlierWindowScore: number;
  delta: number;
  direction: "home_surging" | "home_edge" | "balanced" | "away_edge" | "away_surging";
  swing: "positive_swing" | "negative_swing" | "steady";
  recentEventCount: number;
}

export interface FormationRecommendation {
  currentFormation: string;
  opponentFormation: string | null;
  recommendedFormation: string;
  recommendedTactic: TacticalPosture;
  counters: string[];
  rationale: string;
}

export interface TacticalAnalysisResult {
  mode: "deterministic";
  lang: SupportedLang;
  spendUsd: 0;
  computeTimeMs: number;
  matchContext: {
    formation: string;
    opponentFormation: string | null;
    minute: number;
    phase: MatchPhase;
    score: { home: number; away: number; diff: number };
    tactic: TacticalPosture;
    replayRoot: string | null;
    replayProofBound: boolean;
  };
  stamina: StaminaDiagnostics;
  shotEfficiency: ShotEfficiencyDiagnostics;
  momentum: MomentumDiagnostics;
  formationAdvice: FormationRecommendation;
  alerts: TacticalAlert[];
  citedEvents: CitedEvent[];
  citedPlayers: CitedPlayer[];
  headline: string;
  tacticalCall: string;
  commentary: string;
}

interface FormationProfile {
  counters: string[];
  protectLead: string;
  chaseGoal: string;
  balanced: string;
  weaknessEn: string;
  weaknessEs: string;
}

const FORMATION_PROFILES: Readonly<Record<string, FormationProfile>> = Object.freeze({
  "4-3-3": {
    counters: ["4-2-3-1", "3-5-2", "5-3-2"],
    protectLead: "4-5-1",
    chaseGoal: "3-4-3",
    balanced: "4-3-3",
    weaknessEn: "space behind high wingers on transitions",
    weaknessEs: "espacio a la espalda de los extremos en transiciones",
  },
  "4-4-2": {
    counters: ["4-3-3", "3-5-2", "4-2-3-1"],
    protectLead: "5-3-2",
    chaseGoal: "4-3-3",
    balanced: "4-2-3-1",
    weaknessEn: "central midfield overload against 3-man midfields",
    weaknessEs: "inferioridad numérica en mediocampo ante líneas de 3 volantes",
  },
  "3-5-2": {
    counters: ["4-3-3", "4-2-3-1", "3-4-3"],
    protectLead: "5-3-2",
    chaseGoal: "3-4-3",
    balanced: "3-5-2",
    weaknessEn: "wide flanks behind wingbacks",
    weaknessEs: "las bandas a la espalda de los carrileros",
  },
  "4-2-3-1": {
    counters: ["4-3-3", "4-1-4-1", "3-5-2"],
    protectLead: "4-5-1",
    chaseGoal: "4-3-3",
    balanced: "4-2-3-1",
    weaknessEn: "isolated striker if the double pivot drops too deep",
    weaknessEs: "delantero aislado si el doble pivote retrocede demasiado",
  },
  "5-3-2": {
    counters: ["4-2-3-1", "4-3-3", "3-4-3"],
    protectLead: "5-3-2",
    chaseGoal: "3-5-2",
    balanced: "4-2-3-1",
    weaknessEn: "limited high press and slow wing progression",
    weaknessEs: "presión alta limitada y salida lenta por bandas",
  },
  "4-1-4-1": {
    counters: ["3-5-2", "4-4-2", "4-2-3-1"],
    protectLead: "5-3-2",
    chaseGoal: "4-3-3",
    balanced: "4-1-4-1",
    weaknessEn: "gap between lone striker and midfield line",
    weaknessEs: "distancia entre el delantero centro y la línea de volantes",
  },
  "3-4-3": {
    counters: ["4-5-1", "4-3-3", "5-3-2"],
    protectLead: "5-3-2",
    chaseGoal: "3-4-3",
    balanced: "4-3-3",
    weaknessEn: "wide counter-attack channels against 3 center-backs",
    weaknessEs: "pasillos exteriores ante contragolpes contra línea de 3",
  },
  "4-5-1": {
    counters: ["3-5-2", "4-3-3", "3-4-3"],
    protectLead: "5-3-2",
    chaseGoal: "4-2-3-1",
    balanced: "4-2-3-1",
    weaknessEn: "low box presence when chasing a goal",
    weaknessEs: "poca presencia en el área rival al buscar el empate",
  },
});

const DEFAULT_PROFILE: FormationProfile = FORMATION_PROFILES["4-3-3"];

const MOMENTUM_WEIGHTS: Readonly<Record<string, number>> = Object.freeze({
  GOAL: 4.0,
  PENALTY: 3.0,
  SHOT: 1.5,
  CORNER: 1.0,
  FREE_KICK: 0.8,
  PASS: 0.3,
  // A SAVE event is logged on the attacking team in SimEngine (shot saved by opponent GK),
  // so it grants slight attacking pressure (+0.5) while signaling keeper resistance.
  SAVE: 0.5,
  FOUL: -0.6,
  OFFSIDE: -0.4,
  YELLOW_CARD: -1.5,
  RED_CARD: -4.0,
  INJURY: -1.0,
});

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function ownProp(obj: unknown, key: string): unknown {
  return isRecord(obj) && Object.prototype.hasOwnProperty.call(obj, key) ? obj[key] : undefined;
}

function round1(n: number): number {
  if (!Number.isFinite(n)) return 0;
  const r = Math.round(n * 10) / 10;
  return Object.is(r, -0) ? 0 : r;
}

function round2(n: number): number {
  if (!Number.isFinite(n)) return 0;
  const r = Math.round(n * 100) / 100;
  return Object.is(r, -0) ? 0 : r;
}

function resolvePhase(minute: number): MatchPhase {
  if (!Number.isFinite(minute) || minute < 30) return "opening";
  if (minute < 60) return "midgame";
  if (minute < 75) return "late";
  return "crunch";
}

function resolveStaminaPct(
  player: TacticalPlayerInput,
  inferredScale: 100 | 255,
): number {
  const rawMax = ownProp(player, "maxStamina");
  const denom =
    typeof rawMax === "number" && Number.isFinite(rawMax) && rawMax >= 1
      ? Math.min(1000, rawMax)
      : inferredScale;
  const rawStamina = ownProp(player, "stamina");
  const raw =
    typeof rawStamina === "number" && Number.isFinite(rawStamina) ? Math.max(0, rawStamina) : 0;
  return Math.max(0, Math.min(100, round1((raw / denom) * 100)));
}

function analyzeStamina(
  players: readonly TacticalPlayerInput[],
  minute: number,
  explicitScale: 100 | 255 | undefined,
  legacyContext?: LegacyCoachContextInput,
): StaminaDiagnostics {
  const active = players.filter((p) => isRecord(p) && ownProp(p, "isEliminated") !== true);

  if (active.length === 0) {
    const rawLegacyStamina = ownProp(legacyContext, "stamina");
    const legacyStamina =
      typeof rawLegacyStamina === "number" && Number.isFinite(rawLegacyStamina)
        ? Math.max(0, Math.min(100, round1(rawLegacyStamina)))
        : 100;
    const rawLegacyName = ownProp(legacyContext, "pName");
    const legacyName =
      typeof rawLegacyName === "string" && rawLegacyName.trim().length > 0
        ? rawLegacyName.trim()
        : null;
    const legacyPlayer: CitedPlayer | null = legacyName
      ? {
          playerId: legacyName,
          name: legacyName,
          staminaPct: legacyStamina,
        }
      : null;
    const drainPerMinute = minute > 0 ? round2(Math.max(0, (100 - legacyStamina) / minute)) : 0;
    const projectedMinute90Pct = Math.max(
      0,
      round1(legacyStamina - drainPerMinute * Math.max(0, 90 - minute)),
    );
    const status =
      legacyStamina < 35
        ? "critical"
        : legacyStamina < 60
        ? "high_drain"
        : legacyStamina < 80
        ? "moderate_drain"
        : "optimal";
    return {
      avgPct: legacyStamina,
      minPct: legacyStamina,
      maxPct: legacyStamina,
      activeCount: legacyPlayer ? 1 : 0,
      criticalCount: legacyStamina < 35 ? 1 : 0,
      fatiguedCount: legacyStamina < 60 ? 1 : 0,
      drainPerMinute,
      projectedMinute90Pct,
      lowestPlayer: legacyPlayer,
      fatiguedPlayers: legacyPlayer && legacyStamina < 60 ? [legacyPlayer] : [],
      status,
    };
  }

  const validExplicitScale = explicitScale === 100 || explicitScale === 255 ? explicitScale : undefined;
  const inferredScale: 100 | 255 =
    validExplicitScale ??
    (active.some((p) => {
      const s = ownProp(p, "stamina");
      return typeof s === "number" && Number.isFinite(s) && s > 100;
    })
      ? 255
      : 100);

  const normalized: CitedPlayer[] = active.map((p, idx) => {
    const rawId = ownProp(p, "playerId");
    const rawName = ownProp(p, "name");
    const rawRole = ownProp(p, "role") ?? ownProp(p, "position");
    const playerId = typeof rawId === "string" && rawId.trim().length > 0 ? rawId : `p_${idx + 1}`;
    const name = typeof rawName === "string" && rawName.trim().length > 0 ? rawName : playerId;
    const role = typeof rawRole === "string" && rawRole.trim().length > 0 ? rawRole : undefined;
    return {
      playerId,
      name,
      staminaPct: resolveStaminaPct(p, inferredScale),
      ...(role ? { role } : {}),
    };
  });

  // Deterministic, locale-independent tie-breaking by playerId so ordering is 100% stable
  const sortedByStamina = [...normalized].sort((a, b) => {
    if (a.staminaPct !== b.staminaPct) return a.staminaPct - b.staminaPct;
    return a.playerId < b.playerId ? -1 : a.playerId > b.playerId ? 1 : 0;
  });

  const sumPct = normalized.reduce((acc, p) => acc + p.staminaPct, 0);
  const avgPct = round1(sumPct / normalized.length);
  const minPct = sortedByStamina[0].staminaPct;
  const maxPct = sortedByStamina[sortedByStamina.length - 1].staminaPct;
  const criticalCount = normalized.filter((p) => p.staminaPct < 35).length;
  const fatiguedPlayers = sortedByStamina.filter((p) => p.staminaPct < 60);
  const drainPerMinute = minute > 0 ? round2(Math.max(0, (100 - avgPct) / minute)) : 0;
  const projectedMinute90Pct = Math.max(
    0,
    round1(avgPct - drainPerMinute * Math.max(0, 90 - minute)),
  );

  let status: StaminaDiagnostics["status"] = "optimal";
  if (criticalCount > 0 || avgPct < 40) {
    status = "critical";
  } else if (fatiguedPlayers.length >= 2 || avgPct < 60) {
    status = "high_drain";
  } else if (fatiguedPlayers.length > 0 || avgPct < 80) {
    status = "moderate_drain";
  }

  return {
    avgPct,
    minPct,
    maxPct,
    activeCount: normalized.length,
    criticalCount,
    fatiguedCount: fatiguedPlayers.length,
    drainPerMinute,
    projectedMinute90Pct,
    lowestPlayer: sortedByStamina[0],
    fatiguedPlayers: fatiguedPlayers.slice(0, 5),
    status,
  };
}

function analyzeShots(
  events: readonly TacticalEventInput[],
  score: { home: number; away: number },
): ShotEfficiencyDiagnostics {
  let homeShots = 0;
  let awayShots = 0;
  let homeGoalsFromEvents = 0;
  let awayGoalsFromEvents = 0;
  let homeSaves = 0;
  let awaySaves = 0;
  let homeCorners = 0;
  let awayCorners = 0;
  let homeFouls = 0;
  let awayFouls = 0;
  let homeYellowCards = 0;
  let homeRedCards = 0;

  for (const ev of events) {
    const isHome = ev.team === "home";
    switch (ev.type) {
      case "GOAL":
        if (isHome) {
          homeGoalsFromEvents++;
          homeShots++;
        } else {
          awayGoalsFromEvents++;
          awayShots++;
        }
        break;
      case "SHOT":
      case "PENALTY":
        if (isHome) homeShots++;
        else awayShots++;
        break;
      case "SAVE":
        // In SimEngine, a SAVE event has `team` equal to the shooting team whose shot was saved
        if (isHome) {
          homeShots++;
          awaySaves++;
        } else {
          awayShots++;
          homeSaves++;
        }
        break;
      case "CORNER":
        if (isHome) homeCorners++;
        else awayCorners++;
        break;
      case "FOUL":
        if (isHome) homeFouls++;
        else awayFouls++;
        break;
      case "YELLOW_CARD":
        if (isHome) homeYellowCards++;
        break;
      case "RED_CARD":
        if (isHome) homeRedCards++;
        break;
      default:
        break;
    }
  }

  const homeGoals = Math.max(score.home, homeGoalsFromEvents);
  const awayGoals = Math.max(score.away, awayGoalsFromEvents);
  homeShots = Math.max(homeShots, homeGoals);
  awayShots = Math.max(awayShots, awayGoals);

  const conversionPct = homeShots > 0 ? round1((homeGoals / homeShots) * 100) : 0;
  const awayConversionPct = awayShots > 0 ? round1((awayGoals / awayShots) * 100) : 0;
  const opponentSaveRatePct = homeShots > 0 ? round1((awaySaves / homeShots) * 100) : 0;
  const totalShots = homeShots + awayShots;
  const shotSharePct = totalShots > 0 ? round1((homeShots / totalShots) * 100) : 50;

  let verdict: ShotEfficiencyDiagnostics["verdict"] = "balanced";
  if (totalShots === 0) {
    verdict = "no_shots";
  } else if (awayShots >= homeShots + 3 && awayShots >= 4) {
    verdict = "under_siege";
  } else if (homeShots >= 4 && conversionPct < 15) {
    verdict = "wasteful";
  } else if (homeShots >= 2 && conversionPct >= 30) {
    verdict = "clinical";
  }

  return {
    homeShots,
    awayShots,
    homeGoals,
    awayGoals,
    homeSaves,
    awaySaves,
    homeCorners,
    awayCorners,
    homeFouls,
    awayFouls,
    homeYellowCards,
    homeRedCards,
    conversionPct,
    awayConversionPct,
    opponentSaveRatePct,
    shotSharePct,
    verdict,
  };
}

function eventMomentumValue(ev: TacticalEventInput): number {
  const base = Object.prototype.hasOwnProperty.call(MOMENTUM_WEIGHTS, ev.type)
    ? MOMENTUM_WEIGHTS[ev.type]
    : 0;
  return ev.team === "home" ? base : -base;
}

function analyzeMomentum(events: readonly TacticalEventInput[]): MomentumDiagnostics {
  if (events.length === 0) {
    return {
      score: 0,
      recentWindowScore: 0,
      earlierWindowScore: 0,
      delta: 0,
      direction: "balanced",
      swing: "steady",
      recentEventCount: 0,
    };
  }

  const windowSize = Math.min(8, Math.max(3, Math.ceil(events.length / 2)));
  const recent = events.slice(-windowSize);
  const earlier = events.slice(0, Math.max(0, events.length - windowSize));

  const recentWindowScore = round2(recent.reduce((sum, ev) => sum + eventMomentumValue(ev), 0));
  const earlierWindowScore = round2(earlier.reduce((sum, ev) => sum + eventMomentumValue(ev), 0));
  const totalScore = round2(recentWindowScore + earlierWindowScore);
  const earlierAvg = earlier.length > 0 ? earlierWindowScore / earlier.length : 0;
  const recentAvg = recent.length > 0 ? recentWindowScore / recent.length : 0;
  const delta = round2((recentAvg - earlierAvg) * recent.length);

  let direction: MomentumDiagnostics["direction"] = "balanced";
  if (recentWindowScore >= 4.0) direction = "home_surging";
  else if (recentWindowScore >= 1.2) direction = "home_edge";
  else if (recentWindowScore <= -4.0) direction = "away_surging";
  else if (recentWindowScore <= -1.2) direction = "away_edge";

  let swing: MomentumDiagnostics["swing"] = "steady";
  if (earlier.length > 0 && delta >= 2.0) swing = "positive_swing";
  else if (earlier.length > 0 && delta <= -2.0) swing = "negative_swing";

  return {
    score: totalScore,
    recentWindowScore,
    earlierWindowScore,
    delta,
    direction,
    swing,
    recentEventCount: recent.length,
  };
}

function buildFormationAdvice(
  currentFormation: string,
  opponentFormation: string | null,
  scoreDiff: number,
  minute: number,
  stamina: StaminaDiagnostics,
  shots: ShotEfficiencyDiagnostics,
  momentum: MomentumDiagnostics,
  lang: SupportedLang,
): FormationRecommendation {
  const currentProfile = Object.prototype.hasOwnProperty.call(FORMATION_PROFILES, currentFormation)
    ? FORMATION_PROFILES[currentFormation]
    : DEFAULT_PROFILE;
  const oppProfile =
    opponentFormation && Object.prototype.hasOwnProperty.call(FORMATION_PROFILES, opponentFormation)
      ? FORMATION_PROFILES[opponentFormation]
      : null;

  let recommendedFormation = currentProfile.balanced;
  let recommendedTactic: TacticalPosture = "normal";
  let rationale = "";

  if (shots.homeRedCards > 0) {
    recommendedFormation = "5-3-2";
    recommendedTactic = "defense_total";
    rationale =
      lang === "en"
        ? `Down a player after ${shots.homeRedCards} red card(s); compact into 5-3-2 with defense_total to deny central lanes.`
        : `Con inferioridad tras ${shots.homeRedCards} tarjeta(s) roja(s); compacta en 5-3-2 con defense_total para cerrar el eje central.`;
  } else if (scoreDiff > 0 && (minute >= 70 || momentum.direction === "away_surging" || shots.verdict === "under_siege")) {
    recommendedFormation = currentProfile.protectLead;
    recommendedTactic = "defense_total";
    rationale =
      lang === "en"
        ? `Protecting a +${scoreDiff} lead at ${minute}' under pressure; shift to ${recommendedFormation} (defense_total) to lock down flanks.`
        : `Protegiendo ventaja de +${scoreDiff} al ${minute}' bajo presión; cambia a ${recommendedFormation} (defense_total) para sellar las bandas.`;
  } else if (scoreDiff < 0 && minute >= 55) {
    if (stamina.status === "critical") {
      recommendedFormation = oppProfile ? oppProfile.counters[0] : "4-2-3-1";
      recommendedTactic = "normal";
      rationale =
        lang === "en"
          ? `Trailing by ${Math.abs(scoreDiff)} at ${minute}', but critical stamina (${stamina.avgPct}%) makes attack_total risky; rotate legs and pivot to ${recommendedFormation}.`
          : `Abajo por ${Math.abs(scoreDiff)} al ${minute}', pero la estamina crítica (${stamina.avgPct}%) penaliza attack_total; rota piernas y pasa a ${recommendedFormation}.`;
    } else {
      recommendedFormation = oppProfile ? oppProfile.counters[0] : currentProfile.chaseGoal;
      recommendedTactic = "attack_total";
      rationale =
        lang === "en"
          ? `Trailing by ${Math.abs(scoreDiff)} at ${minute}' with ${stamina.avgPct}% avg stamina; push into ${recommendedFormation} with attack_total to overload the box.`
          : `Abajo por ${Math.abs(scoreDiff)} al ${minute}' con ${stamina.avgPct}% de estamina media; sube a ${recommendedFormation} con attack_total para sobrecargar el área.`;
    }
  } else if (oppProfile) {
    recommendedFormation = oppProfile.counters[0];
    recommendedTactic =
      stamina.status === "critical"
        ? "defense_total"
        : momentum.direction === "home_surging" && stamina.avgPct >= 65
        ? "attack_total"
        : "normal";
    rationale =
      lang === "en"
        ? `Counter opponent ${opponentFormation} with ${recommendedFormation} to exploit ${oppProfile.weaknessEn}.`
        : `Contrarresta el ${opponentFormation} rival con ${recommendedFormation} para explotar ${oppProfile.weaknessEs}.`;
  } else if (shots.verdict === "wasteful") {
    recommendedFormation = "4-2-3-1";
    recommendedTactic = stamina.avgPct >= 65 ? "normal" : "defense_total";
    rationale =
      lang === "en"
        ? `Low conversion (${shots.conversionPct}% on ${shots.homeShots} shots); switch to 4-2-3-1 to add a #10 creator inside the box.`
        : `Conversión baja (${shots.conversionPct}% en ${shots.homeShots} tiros); ajusta a 4-2-3-1 para sumar un mediapunta dentro del área.`;
  } else if (stamina.status === "critical" || stamina.status === "high_drain") {
    recommendedFormation = currentProfile.protectLead;
    recommendedTactic = "normal";
    rationale =
      lang === "en"
        ? `Manage fatigue (${stamina.avgPct}% avg stamina); tighten spacing in ${recommendedFormation} and preserve sprint energy.`
        : `Gestiona la fatiga (${stamina.avgPct}% de estamina media); acorta distancias en ${recommendedFormation} para conservar energía.`;
  } else {
    recommendedFormation = currentProfile.balanced;
    recommendedTactic = "normal";
    rationale =
      lang === "en"
        ? `Structure in ${currentFormation} is balanced; watch ${currentProfile.weaknessEn}.`
        : `Estructura equilibrada en ${currentFormation}; vigila ${currentProfile.weaknessEs}.`;
  }

  const counters = oppProfile ? [...oppProfile.counters] : [...currentProfile.counters];

  return {
    currentFormation,
    opponentFormation,
    recommendedFormation,
    recommendedTactic,
    counters,
    rationale,
  };
}

/**
 * Deterministically analyzes matchday telemetry in EN or ES at $0 LLM spend (`<2ms`).
 */
export function analyzeTactics(input: TacticalAnalysisInput): TacticalAnalysisResult {
  const startMs = performance.now();
  const safeInput = isRecord(input) ? input : {};
  const lang: SupportedLang = ownProp(safeInput, "lang") === "en" ? "en" : "es";

  const rawFormation = ownProp(safeInput, "formation");
  const formation =
    typeof rawFormation === "string" && rawFormation.trim().length > 0
      ? rawFormation.trim()
      : "4-3-3";

  const rawOpponentFormation = ownProp(safeInput, "opponentFormation");
  const opponentFormation =
    typeof rawOpponentFormation === "string" && rawOpponentFormation.trim().length > 0
      ? rawOpponentFormation.trim()
      : null;

  const rawPlayers = ownProp(safeInput, "players");
  const players: TacticalPlayerInput[] = Array.isArray(rawPlayers)
    ? (rawPlayers.filter((p) => isRecord(p)) as unknown as TacticalPlayerInput[])
    : [];

  const rawEvents = ownProp(safeInput, "recentEvents");
  const recentEvents: TacticalEventInput[] = Array.isArray(rawEvents)
    ? rawEvents
        .filter((e) => {
          if (!isRecord(e)) return false;
          const team = ownProp(e, "team");
          const type = ownProp(e, "type");
          return typeof type === "string" && (team === "home" || team === "away");
        })
        .map((e, idx) => {
          const evRec = e as Record<string, unknown>;
          const rawId = ownProp(evRec, "id");
          const rawMin = ownProp(evRec, "minute");
          const rawPId = ownProp(evRec, "playerId");
          const rawPName = ownProp(evRec, "playerName");
          return {
            id:
              typeof rawId === "number" && Number.isFinite(rawId) && rawId >= 0
                ? Math.floor(rawId)
                : idx + 1,
            minute:
              typeof rawMin === "number" && Number.isFinite(rawMin)
                ? Math.max(0, Math.min(150, Math.floor(rawMin)))
                : 0,
            type: (ownProp(evRec, "type") as string).trim().toUpperCase(),
            team: ownProp(evRec, "team") as "home" | "away",
            ...(typeof rawPId === "string" && rawPId.length > 0 ? { playerId: rawPId } : {}),
            ...(typeof rawPName === "string" && rawPName.length > 0
              ? { playerName: rawPName }
              : {}),
          };
        })
    : [];

  const rawTactic = ownProp(safeInput, "tactic");
  const tactic: TacticalPosture =
    rawTactic === "defense_total" || rawTactic === "attack_total" || rawTactic === "normal"
      ? rawTactic
      : "normal";

  const maxEventMinute = recentEvents.reduce(
    (m, e) => (Number.isFinite(e.minute) ? Math.max(m, e.minute) : m),
    0,
  );
  const rawMinute = ownProp(safeInput, "minute");
  const minute =
    typeof rawMinute === "number" && Number.isFinite(rawMinute)
      ? Math.max(0, Math.min(150, Math.floor(rawMinute)))
      : maxEventMinute;

  const rawScore = ownProp(safeInput, "score");
  const rawHomeScore = ownProp(rawScore, "home");
  const rawAwayScore = ownProp(rawScore, "away");
  const score = {
    home:
      typeof rawHomeScore === "number" && Number.isFinite(rawHomeScore)
        ? Math.max(0, Math.min(99, Math.floor(rawHomeScore)))
        : recentEvents.filter((e) => e.type === "GOAL" && e.team === "home").length,
    away:
      typeof rawAwayScore === "number" && Number.isFinite(rawAwayScore)
        ? Math.max(0, Math.min(99, Math.floor(rawAwayScore)))
        : recentEvents.filter((e) => e.type === "GOAL" && e.team === "away").length,
  };
  const scoreDiff = score.home - score.away;
  const phase = resolvePhase(minute);

  const rawReplayRoot = ownProp(safeInput, "replayRoot");
  const replayProofBound = isValidReplayRoot(rawReplayRoot);
  const replayRoot = replayProofBound ? rawReplayRoot.toLowerCase() : null;

  const rawScale = ownProp(safeInput, "staminaScale");
  const staminaScale: 100 | 255 | undefined =
    rawScale === 100 || rawScale === 255 ? rawScale : undefined;

  const rawLegacyCtx = ownProp(safeInput, "legacyContext");
  const legacyContext = isRecord(rawLegacyCtx)
    ? (rawLegacyCtx as unknown as LegacyCoachContextInput)
    : undefined;

  const stamina = analyzeStamina(players, minute, staminaScale, legacyContext);
  const shotEfficiency = analyzeShots(recentEvents, score);
  const momentum = analyzeMomentum(recentEvents);
  const formationAdvice = buildFormationAdvice(
    formation,
    opponentFormation,
    scoreDiff,
    minute,
    stamina,
    shotEfficiency,
    momentum,
    lang,
  );

  // Build deterministic grounded alerts
  const alerts: TacticalAlert[] = [];

  if (stamina.status === "critical" && stamina.lowestPlayer) {
    alerts.push({
      code: "STAMINA_CRITICAL",
      severity: "critical",
      message:
        lang === "en"
          ? `Critical stamina on ${stamina.lowestPlayer.name} (${stamina.lowestPlayer.staminaPct}%, team avg ${stamina.avgPct}%); substitute or restore energy now.`
          : `Estamina crítica en ${stamina.lowestPlayer.name} (${stamina.lowestPlayer.staminaPct}%, media ${stamina.avgPct}%); sustituye o recarga energía ahora.`,
    });
  } else if (
    (stamina.status === "high_drain" || stamina.status === "moderate_drain") &&
    stamina.lowestPlayer
  ) {
    alerts.push({
      code: "STAMINA_FATIGUE",
      severity: "warn",
      message:
        lang === "en"
          ? `Stamina drain detected: ${stamina.lowestPlayer.name} at ${stamina.lowestPlayer.staminaPct}% (projected ${stamina.projectedMinute90Pct}% by 90').`
          : `Desgaste de estamina: ${stamina.lowestPlayer.name} al ${stamina.lowestPlayer.staminaPct}% (proyección ${stamina.projectedMinute90Pct}% al 90').`,
    });
  }

  if (shotEfficiency.homeRedCards > 0) {
    alerts.push({
      code: "RED_CARD_SHORT_HANDED",
      severity: "critical",
      message:
        lang === "en"
          ? `Playing short-handed (${shotEfficiency.homeRedCards} red card); prioritize compact defensive shape.`
          : `Jugando en inferioridad (${shotEfficiency.homeRedCards} tarjeta roja); prioriza bloque defensivo compacto.`,
    });
  }

  if (shotEfficiency.verdict === "wasteful") {
    alerts.push({
      code: "LOW_SHOT_EFFICIENCY",
      severity: "warn",
      message:
        lang === "en"
          ? `Low shot efficiency: ${shotEfficiency.homeGoals}/${shotEfficiency.homeShots} (${shotEfficiency.conversionPct}%), opponent GK saved ${shotEfficiency.awaySaves}.`
          : `Baja eficacia de tiro: ${shotEfficiency.homeGoals}/${shotEfficiency.homeShots} (${shotEfficiency.conversionPct}%), portero rival paró ${shotEfficiency.awaySaves}.`,
    });
  } else if (shotEfficiency.verdict === "under_siege") {
    alerts.push({
      code: "UNDER_SIEGE",
      severity: "critical",
      message:
        lang === "en"
          ? `Under heavy shot pressure (${shotEfficiency.homeShots} vs ${shotEfficiency.awayShots} shots); reinforce midfield screen.`
          : `Bajo fuerte asedio de remates (${shotEfficiency.homeShots} vs ${shotEfficiency.awayShots} tiros); refuerza la contención en mediocampo.`,
    });
  }

  if (momentum.swing === "negative_swing" || momentum.direction === "away_surging") {
    alerts.push({
      code: "MOMENTUM_NEGATIVE_SWING",
      severity: "warn",
      message:
        lang === "en"
          ? `Negative momentum swing (recent index ${momentum.recentWindowScore}, delta ${momentum.delta}); slow the tempo.`
          : `Caída de impulso reciente (índice ${momentum.recentWindowScore}, delta ${momentum.delta}); frena el ritmo del partido.`,
    });
  } else if (momentum.swing === "positive_swing" || momentum.direction === "home_surging") {
    alerts.push({
      code: "MOMENTUM_POSITIVE_SWING",
      severity: "info",
      message:
        lang === "en"
          ? `Positive momentum surge (recent index +${momentum.recentWindowScore}); press the advantage while legs hold.`
          : `Impulso favorable (índice +${momentum.recentWindowScore}); aprovecha la inercia mientras responda la estamina.`,
    });
  }

  const rawSameCountry = ownProp(legacyContext, "sameCountry");
  const rawSameClub = ownProp(legacyContext, "sameClub");
  const validSameCountry =
    typeof rawSameCountry === "number" && Number.isFinite(rawSameCountry)
      ? Math.max(0, Math.min(11, Math.floor(rawSameCountry)))
      : undefined;
  const validSameClub =
    typeof rawSameClub === "number" && Number.isFinite(rawSameClub)
      ? Math.max(0, Math.min(11, Math.floor(rawSameClub)))
      : undefined;

  if (
    legacyContext &&
    ((validSameCountry !== undefined && validSameCountry < 11) ||
      (validSameClub !== undefined && validSameClub < 11))
  ) {
    const sc = validSameCountry ?? 1;
    const cl = validSameClub ?? 1;
    alerts.push({
      code: "SYNERGY_OPPORTUNITY",
      severity: "info",
      message:
        lang === "en"
          ? `Starter XI chemistry: Nation ${sc}/11, Club ${cl}/11 — aligning a full XI boosts in-game match stats.`
          : `Química Starter XI: País ${sc}/11, Club ${cl}/11 — completar el once potencia las estadísticas de partido.`,
    });
  }

  if (rawReplayRoot && !replayProofBound) {
    alerts.push({
      code: "REPLAY_PROOF_UNBOUND",
      severity: "info",
      message:
        lang === "en"
          ? "Submitted replayRoot is not a valid 64-hex SHA-256 commitment; analysis is unanchored."
          : "El replayRoot enviado no es un SHA-256 válido de 64 hex; análisis sin anclaje criptográfico.",
    });
  }

  // Cite the most impactful events deterministically (goals, cards, penalties, shots/saves, latest)
  const priorityTypes = new Set(["GOAL", "RED_CARD", "PENALTY", "YELLOW_CARD", "SAVE", "SHOT"]);
  const highImpact = recentEvents.filter((e) => priorityTypes.has(e.type)).slice(-5);
  const citedSource = highImpact.length > 0 ? highImpact : recentEvents.slice(-3);
  const citedEvents: CitedEvent[] = citedSource.map((e) => ({
    id: e.id,
    minute: e.minute,
    type: e.type,
    team: e.team,
    ...(e.playerId ? { playerId: e.playerId } : {}),
  }));

  const citedPlayers: CitedPlayer[] =
    stamina.fatiguedPlayers.length > 0
      ? stamina.fatiguedPlayers.slice(0, 3)
      : stamina.lowestPlayer
      ? [stamina.lowestPlayer]
      : [];

  // Build concise, grounded EN/ES headline, tacticalCall, and query-aware commentary
  const scoreStr = `${score.home}-${score.away}`;
  const proofTag = replayProofBound && replayRoot ? ` [proof:${replayRoot.slice(0, 10)}]` : "";
  const rawSpotlightPlayerId = ownProp(safeInput, "playerId");
  const rawLegacyPName = ownProp(legacyContext, "pName");
  const spotlightName =
    (typeof rawSpotlightPlayerId === "string" && rawSpotlightPlayerId.trim().length > 0
      ? rawSpotlightPlayerId.trim()
      : null) ||
    stamina.lowestPlayer?.name ||
    (typeof rawLegacyPName === "string" && rawLegacyPName.trim().length > 0
      ? rawLegacyPName.trim()
      : null) ||
    (lang === "en" ? "the squad" : "la plantilla");

  const headline =
    lang === "en"
      ? `${minute}' (${scoreStr}) · ${formation} · Stamina ${stamina.avgPct}% · Shots ${shotEfficiency.homeShots}-${shotEfficiency.awayShots} (${shotEfficiency.conversionPct}%)${proofTag}`
      : `${minute}' (${scoreStr}) · ${formation} · Estamina ${stamina.avgPct}% · Tiros ${shotEfficiency.homeShots}-${shotEfficiency.awayShots} (${shotEfficiency.conversionPct}%)${proofTag}`;

  const tacticalCall =
    lang === "en"
      ? `Call: ${formationAdvice.recommendedFormation} (${formationAdvice.recommendedTactic}). ${formationAdvice.rationale}`
      : `Orden táctica: ${formationAdvice.recommendedFormation} (${formationAdvice.recommendedTactic}). ${formationAdvice.rationale}`;

  const rawQuery = ownProp(safeInput, "query");
  const queryLower = (typeof rawQuery === "string" ? rawQuery.normalize("NFC") : "").toLowerCase();
  const asksStamina = /stamina|estamina|fatig|tired|cansad|energ|poti|poci[oó]n|sub/.test(queryLower);
  const asksFormation = /formaci[oó]n|formation|counter|contra|tactic|t[aá]ctic|system|sistema|esquema/.test(queryLower);
  const asksShots = /shot|tiro|gol|goal|efic|conver|remat|ataq|attack|porter/.test(queryLower);
  const asksMomentum = /momentum|impulso|ritmo|tempo|swing|presi[oó]n|press/.test(queryLower);
  const asksProof = /proof|replay|hash|sha|verif|root|raiz|ra[ií]z/.test(queryLower);

  const summaryParts: string[] = [];
  if (lang === "en") {
    summaryParts.push(`[Tactical Copilot · ${minute}' · ${scoreStr}]`);
    if (asksStamina) {
      summaryParts.push(
        stamina.lowestPlayer
          ? `Stamina avg ${stamina.avgPct}% (lowest: ${stamina.lowestPlayer.name} at ${stamina.lowestPlayer.staminaPct}%, drain ${stamina.drainPerMinute}%/min).`
          : `Squad stamina avg ${stamina.avgPct}% (drain ${stamina.drainPerMinute}%/min).`,
      );
    } else if (asksShots) {
      summaryParts.push(
        `Shot efficiency: ${shotEfficiency.homeGoals}/${shotEfficiency.homeShots} (${shotEfficiency.conversionPct}%), opponent ${shotEfficiency.awayGoals}/${shotEfficiency.awayShots}, verdict ${shotEfficiency.verdict}.`,
      );
    } else if (asksMomentum) {
      summaryParts.push(
        `Momentum is ${momentum.direction} (recent ${momentum.recentWindowScore}, swing ${momentum.swing}).`,
      );
    } else if (asksProof) {
      summaryParts.push(
        replayProofBound && replayRoot
          ? `Matchday proof bound to SHA-256 root ${replayRoot.slice(0, 16)}... across ${recentEvents.length} events.`
          : `No 64-hex SHA-256 replayRoot attached yet; generate one via SimEngine.computeReplayRoot().`,
      );
    } else if (asksFormation) {
      summaryParts.push(
        `Formation read (${formation}${opponentFormation ? ` vs ${opponentFormation}` : ""}): best counters [${formationAdvice.counters.join(", ")}].`,
      );
    } else {
      summaryParts.push(
        `Focus ${spotlightName}: stamina ${stamina.avgPct}%, shots ${shotEfficiency.homeShots}-${shotEfficiency.awayShots} (${shotEfficiency.conversionPct}%), momentum ${momentum.direction}.`,
      );
    }
    summaryParts.push(tacticalCall);
    if (alerts.length > 0) {
      summaryParts.push(alerts[0].message);
    }
  } else {
    summaryParts.push(`[Copiloto Táctico · ${minute}' · ${scoreStr}]`);
    if (asksStamina) {
      summaryParts.push(
        stamina.lowestPlayer
          ? `Estamina media ${stamina.avgPct}% (mínima: ${stamina.lowestPlayer.name} con ${stamina.lowestPlayer.staminaPct}%, desgaste ${stamina.drainPerMinute}%/min).`
          : `Estamina media del equipo ${stamina.avgPct}% (desgaste ${stamina.drainPerMinute}%/min).`,
      );
    } else if (asksShots) {
      summaryParts.push(
        `Eficacia de tiro: ${shotEfficiency.homeGoals}/${shotEfficiency.homeShots} (${shotEfficiency.conversionPct}%), rival ${shotEfficiency.awayGoals}/${shotEfficiency.awayShots}, estado ${shotEfficiency.verdict}.`,
      );
    } else if (asksMomentum) {
      summaryParts.push(
        `Impulso actual: ${momentum.direction} (índice reciente ${momentum.recentWindowScore}, giro ${momentum.swing}).`,
      );
    } else if (asksProof) {
      summaryParts.push(
        replayProofBound && replayRoot
          ? `Prueba de partido vinculada al root SHA-256 ${replayRoot.slice(0, 16)}... con ${recentEvents.length} eventos.`
          : `Sin replayRoot SHA-256 adjunto todavía; calcúlalo con SimEngine.computeReplayRoot().`,
      );
    } else if (asksFormation) {
      summaryParts.push(
        `Lectura de formación (${formation}${opponentFormation ? ` vs ${opponentFormation}` : ""}): mejores respuestas [${formationAdvice.counters.join(", ")}].`,
      );
    } else {
      summaryParts.push(
        `Foco ${spotlightName}: estamina ${stamina.avgPct}%, tiros ${shotEfficiency.homeShots}-${shotEfficiency.awayShots} (${shotEfficiency.conversionPct}%), impulso ${momentum.direction}.`,
      );
    }
    summaryParts.push(tacticalCall);
    if (alerts.length > 0) {
      summaryParts.push(alerts[0].message);
    }
  }

  const computeTimeMs = round2(performance.now() - startMs);

  return {
    mode: "deterministic",
    lang,
    spendUsd: 0,
    computeTimeMs,
    matchContext: {
      formation,
      opponentFormation,
      minute,
      phase,
      score: { home: score.home, away: score.away, diff: scoreDiff },
      tactic,
      replayRoot,
      replayProofBound,
    },
    stamina,
    shotEfficiency,
    momentum,
    formationAdvice,
    alerts,
    citedEvents,
    citedPlayers,
    headline,
    tacticalCall,
    commentary: summaryParts.join(" "),
  };
}
