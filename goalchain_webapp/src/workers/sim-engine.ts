/** Core match simulation engine — runs in Web Worker */

import type { 
  PlayerStats, Team, MatchState, MatchEvent, EventType, SimConfig, CommentaryLine 
} from './types';

const EVENT_TYPES: EventType[] = [
  'KICKOFF', 'PASS', 'SHOT', 'GOAL', 'SAVE', 'FOUL', 'OFFSIDE', 
  'SUBSTITUTION', 'INJURY', 'YELLOW_CARD', 'RED_CARD', 
  'HALFTIME', 'FULLTIME', 'CORNER', 'FREE_KICK', 'PENALTY'
];

const EVENT_WEIGHTS: Record<EventType, number> = {
  KICKOFF: 1,
  PASS: 35,
  SHOT: 8,
  GOAL: 2,
  SAVE: 3,
  FOUL: 12,
  OFFSIDE: 4,
  SUBSTITUTION: 1,
  INJURY: 1,
  YELLOW_CARD: 2,
  RED_CARD: 0.5,
  HALFTIME: 1,
  FULLTIME: 1,
  CORNER: 3,
  FREE_KICK: 5,
  PENALTY: 0.5,
};

const COMMENTARY_TEMPLATES: Record<EventType, string[]> = {
  KICKOFF: [
    "⚽ {homeTeam} vs {awayTeam} — el balón rueda en el GoalChain Stadium!",
    "🎙️ ¡Arranca el partido! {homeTeam} sale con todo contra {awayTeam}.",
    "⚽ Silbato inicial. La tensión se siente en el aire digital.",
  ],
  PASS: [
    "🔄 {playerName} filtra un pase preciso hacia la zona de ataque.",
    "⚡ Pase rápido de {playerName}, el mediocampo se activa.",
    "🎯 {playerName} toca de primera, buscando profundidad.",
    "🔥 Intercambio veloz en el centro del campo, {playerName} distribuye.",
  ],
  SHOT: [
    "💥 ¡DISPARO! {playerName} prueba fortuna desde fuera del área!",
    "🎯 {playerName} se saca un latigazo... ¡va con mucho peligro!",
    "⚽ ¡TIRO A PUERTA! {playerName} no lo duda y fusila.",
    "🔥 {playerName} arma la pierna y manda un misil hacia la escuadra.",
  ],
  GOAL: [
    "⚽⚽⚽ ¡¡¡GOOOOOOL!!! {playerName} marca el {score} para {team}!",
    "🔥🔥🔥 ¡GOLAZO DE {playerName}! {team} se pone {score} arriba!",
    "🎉 ¡EXPLOTA EL ESTADIO! {playerName} anota y la grada enloquece!",
    "⚡ ¡GOL DE ANTOLOGÍA! {playerName} hace magia y celebra con la afición!",
  ],
  SAVE: [
    "🧤 ¡PARADÓN! El portero de {team} vuela y evita el gol de {playerName}!",
    "🛡️ ¡QUÉ REFLEJOS! La manopla salvadora del guardameta de {team}.",
    "🧱 ¡MURO INAQUEBRANTABLE! El cancerbero de {team} blinda la portería.",
    "✋ ¡MANO PROVIDENCIAL! El portero de {team} dice NO al remate de {playerName}.",
  ],
  FOUL: [
    "🟨 Falta de {playerName} sobre el rival. El árbitro pita.",
    "⚠️ Entrada dura de {playerName}, juego parado.",
    "🛑 Falta táctica de {playerName}, frena el contraataque.",
  ],
  OFFSIDE: [
    "🚫 ¡FUERA DE JUEGO! {playerName} se adelantó un paso.",
    "📏 Bandera arriba: posición irregular de {playerName}.",
  ],
  SUBSTITUTION: [
    "🔄 Cambio en {team}: entra {playerName}, sale el dorsal {playerId}.",
    "🔁 Sustitución: {team} refresca el once con {playerName}.",
  ],
  INJURY: [
    "🤕 {playerName} pide la camilla, parece que ha sentido algo.",
    "🩹 Parón médico: {playerName} recibe asistencia en el terreno.",
  ],
  YELLOW_CARD: [
    "🟨 Amarilla para {playerName} por protestar la decisión.",
    "⚠️ Tarjeta amarilla a {playerName}, se calientan los ánimos.",
  ],
  RED_CARD: [
    "🟥 ¡ROJA DIRECTA! {playerName} se va a la caseta antes de tiempo.",
    "🚫 Expulsión: {team} se queda con 10 tras la roja a {playerName}.",
  ],
  HALFTIME: [
    "🍊 DESCANSO. {homeTeam} {homeScore} - {awayScore} {awayTeam}. Análisis táctico en 15 minutos.",
    "⏸️ FIN DE LA PRIMERA PARTE. Marcador: {homeScore}-{awayScore}.",
  ],
  FULLTIME: [
    "🏁 ¡FINAL DEL PARTIDO! {homeTeam} {homeScore} - {awayScore} {awayTeam}.",
    "⏹️ Pita el árbitro. Victoria para {winner} en GoalChain World Cup.",
  ],
  CORNER: [
    "🎯 Córner a favor de {team}. {playerName} prepara el centro.",
    "⚽ Saque de esquina: {team} busca la cabeza de su delantero.",
  ],
  FREE_KICK: [
    "⚖️ Falta al borde del área para {team}. {playerName} se pone delante del balón.",
    "🎯 Tiro libre peligroso: {playerName} mira la portería, mide la distancia.",
  ],
  PENALTY: [
    "⚽¡PENALTI! {playerName} coloca el balón en el punto fatídico.",
    "🎯 Máxima pena para {team}. {playerName} asume la responsabilidad.",
  ],
};

export class SimEngine {
  private config: SimConfig;
  private readonly initialHomeTeam: Team;
  private readonly initialAwayTeam: Team;
  private homeTeam: Team;
  private awayTeam: Team;
  private state: MatchState;
  private eventId = 0;
  private commentaryId = 0;
  private readonly initialSeed: number;
  private rngSeed: number;
  private lastCommentaryTime = 0;
  private homeTactic: 'normal' | 'defense_total' | 'attack_total' = 'normal';

  constructor(config: SimConfig, homeTeam: Team, awayTeam: Team) {
    this.config = config;
    this.initialHomeTeam = this.cloneTeam(homeTeam);
    this.initialAwayTeam = this.cloneTeam(awayTeam);
    this.homeTeam = this.cloneTeam(homeTeam);
    this.awayTeam = this.cloneTeam(awayTeam);
    this.initialSeed =
      typeof config.seed === 'number' && Number.isFinite(config.seed)
        ? (Math.floor(config.seed) >>> 0)
        : (Date.now() >>> 0);
    this.rngSeed = this.initialSeed;
    this.state = this.initialState();
  }

  private cloneTeam(team: Team): Team {
    return {
      ...team,
      players: team.players.map(p => ({ ...p })),
    };
  }

  private initialState(): MatchState {
    return {
      minute: 0,
      second: 0,
      half: 1,
      homeScore: 0,
      awayScore: 0,
      ballPosition: { x: 50, y: 50 },
      ballVelocity: { x: 0, y: 0 },
      possession: 'neutral',
      homeTeam: this.homeTeam,
      awayTeam: this.awayTeam,
      eventLog: [],
      commentary: [],
    };
  }

  private seededRandom(): number {
    this.rngSeed = (this.rngSeed * 1664525 + 1013904223) >>> 0;
    return this.rngSeed / 0x100000000;
  }

  private weightedRandomEvent(): EventType {
    const total = Object.values(EVENT_WEIGHTS).reduce((a, b) => a + b, 0);
    let roll = this.seededRandom() * total;
    for (const [event, weight] of Object.entries(EVENT_WEIGHTS)) {
      roll -= weight;
      if (roll <= 0) return event as EventType;
    }
    return 'PASS';
  }

  private getPlayerEffectiveSpeed(player: PlayerStats, teamId: string): number {
    const tirednessFactor = 0.5 + 0.5 * (player.stamina / 255);
    let speed = player.speed * tirednessFactor;
    if (teamId === 'home' && this.homeTactic === 'attack_total') {
      const isAttacker = player.shotPower >= 200 || (player as any).role === 'Delantero' || (player as any).position === 'FWD';
      if (isAttacker) {
        speed *= 1.3;
      }
    }
    return Math.min(255, speed);
  }

  private getPlayerEffectiveShotPower(player: PlayerStats, teamId: string): number {
    const tirednessFactor = 0.5 + 0.5 * (player.stamina / 255);
    let shot = player.shotPower * tirednessFactor;
    if (teamId === 'home' && this.homeTactic === 'attack_total') {
      const isAttacker = player.shotPower >= 200 || (player as any).role === 'Delantero' || (player as any).position === 'FWD';
      if (isAttacker) {
        shot *= 1.3;
      }
    }
    return Math.min(255, shot);
  }

  private getTeamStrength(team: Team): number {
    const activePlayers = team.players.filter(p => !p.isEliminated);
    if (activePlayers.length === 0) return 10;
    const avgSpeed = activePlayers.reduce((a, p) => a + this.getPlayerEffectiveSpeed(p, team.id), 0) / activePlayers.length;
    const avgShot = activePlayers.reduce((a, p) => a + this.getPlayerEffectiveShotPower(p, team.id), 0) / activePlayers.length;
    const avgStam = activePlayers.reduce((a, p) => a + p.stamina, 0) / activePlayers.length;
    return (avgSpeed + avgShot + avgStam) / 3;
  }

  private selectPlayer(team: Team, preferAttacker = false): PlayerStats | null {
    const active = team.players.filter(p => !p.isEliminated);
    if (active.length === 0) return null;
    if (preferAttacker) {
      const sorted = [...active].sort((a, b) => b.shotPower - a.shotPower);
      return sorted[Math.floor(this.seededRandom() * Math.min(3, sorted.length))];
    }
    return active[Math.floor(this.seededRandom() * active.length)];
  }

  private isHomeEvent(): boolean {
    const activeHome = this.homeTeam.players.filter(p => !p.isEliminated);
    const activeAway = this.awayTeam.players.filter(p => !p.isEliminated);

    const homeSpeedAvg = activeHome.length > 0
      ? activeHome.reduce((sum, p) => sum + this.getPlayerEffectiveSpeed(p, 'home'), 0) / activeHome.length
      : 100;
    const awaySpeedAvg = activeAway.length > 0
      ? activeAway.reduce((sum, p) => sum + this.getPlayerEffectiveSpeed(p, 'away'), 0) / activeAway.length
      : 100;

    let homeTacticFactor = 1.0;
    if (this.homeTactic === 'attack_total') {
      homeTacticFactor = 1.3;
    } else if (this.homeTactic === 'defense_total') {
      homeTacticFactor = 0.6;
    }

    const homePower = homeSpeedAvg * homeTacticFactor;
    const awayPower = awaySpeedAvg;
    const total = homePower + awayPower;

    if (!Number.isFinite(total) || total <= 0) {
      return this.seededRandom() < 0.5;
    }

    return this.seededRandom() < (homePower / total);
  }

  private decayStamina(): void {
    const baseDecay = 0.4;
    const homeDecay = this.homeTactic === 'attack_total' ? baseDecay * 2 : baseDecay;
    const awayDecay = baseDecay;

    this.homeTeam.players.forEach(p => {
      if (!p.isEliminated) {
        const resistance = 1.5 - (p.stamina / 255);
        p.stamina = Math.max(0, p.stamina - homeDecay * resistance);
      }
    });

    this.awayTeam.players.forEach(p => {
      if (!p.isEliminated) {
        const resistance = 1.5 - (p.stamina / 255);
        p.stamina = Math.max(0, p.stamina - awayDecay * resistance);
      }
    });
  }

  public setTactic(tactic: 'normal' | 'defense_total' | 'attack_total'): CommentaryLine {
    this.homeTactic = tactic;
    let text = '';
    if (tactic === 'defense_total') {
      text = "🎙️ [IA Commentator]: ¡Defensa Total activada! El manager ordena colgarse del travesaño para proteger el marcador.";
    } else if (tactic === 'attack_total') {
      text = "🎙️ [IA Commentator]: ¡El manager ordena adelantar líneas! ¡Ataque Total activado! El equipo corre a máxima velocidad pero la fatiga acecha...";
    } else {
      text = "🎙️ [IA Commentator]: El manager reestablece el esquema táctico original para equilibrar el juego.";
    }
    return this.injectCommentary(text, 'analytical', 'SUBSTITUTION', 'home');
  }

  public applyEnergyBoost(playerId: string): CommentaryLine | null {
    const player = this.homeTeam.players.find(p => p.playerId === playerId);
    if (!player) return null;
    player.stamina = Math.min(255, player.stamina + 0.45 * 255);
    const text = `🎙️ [IA Commentator]: ¡Inyección de energía premium! El manager gasta 15 $GCH para revitalizar la stamina de ${player.name}!`;
    return this.injectCommentary(text, 'excited', 'INJURY', 'home', player.name);
  }

  public substitutePlayer(playerOutId: string, playerIn: PlayerStats): CommentaryLine | null {
    const idx = this.homeTeam.players.findIndex(p => p.playerId === playerOutId);
    if (idx === -1) return null;
    const playerOut = this.homeTeam.players[idx];
    this.homeTeam.players[idx] = { ...playerIn };
    const text = `🎙️ [IA Commentator]: ¡Cambio de emergencia! Sale ${playerOut.name} exhausto y entra el fresco ${playerIn.name} desde el banquillo NFT.`;
    return this.injectCommentary(text, 'analytical', 'SUBSTITUTION', 'home', playerIn.name);
  }

  public injectCommentary(text: string, emotion: CommentaryLine['emotion'], eventType: EventType, team: 'home' | 'away', playerName?: string): CommentaryLine {
    this.commentaryId++;
    const line: CommentaryLine = {
      id: this.commentaryId,
      timestamp: Date.now(),
      eventType,
      text,
      emotion,
      team,
      playerName
    };
    this.state.commentary.push(line);
    return line;
  }

  private generateEvent(eventType: EventType): MatchEvent {
    const isHome = this.isHomeEvent();
    const team = isHome ? 'home' : 'away';
    const teamObj = isHome ? this.homeTeam : this.awayTeam;

    let resolvedType = eventType;
    let desc = '';

    const player = this.selectPlayer(teamObj, resolvedType === 'SHOT' || resolvedType === 'GOAL');
    const assister = resolvedType === 'GOAL' ? this.selectPlayer(teamObj) : undefined;

    // Resolve shots dynamically based on shooter shotPower vs opponent GK defense
    if (resolvedType === 'SHOT' || resolvedType === 'GOAL' || resolvedType === 'SAVE') {
      const defenderTeam = isHome ? this.awayTeam : this.homeTeam;
      const goalkeeper = defenderTeam.players.find(p => (p as any).role === 'Portero' || (p as any).position === 'GK') || defenderTeam.players[defenderTeam.players.length - 1];
      
      let shotPowerVal = player ? this.getPlayerEffectiveShotPower(player, isHome ? 'home' : 'away') : 150;
      let gkDefVal = goalkeeper ? (goalkeeper.stamina * 0.4 + 100) : 150;
      
      if (!isHome && this.homeTactic === 'defense_total') {
        gkDefVal *= 1.4;
      }
      
      const denom = shotPowerVal + gkDefVal;
      const goalProb = Number.isFinite(denom) && denom > 0 ? shotPowerVal / denom : 0.5;
      if (this.seededRandom() < goalProb) {
        resolvedType = 'GOAL';
      } else {
        resolvedType = 'SAVE';
      }
    }

    this.eventId++;
    return {
      id: this.eventId,
      type: resolvedType,
      minute: this.state.minute,
      second: this.state.second,
      team,
      playerId: player?.playerId,
      playerName: player?.name,
      assisterId: assister?.playerId,
      assisterName: assister?.name,
      x: this.state.ballPosition.x,
      y: this.state.ballPosition.y,
      description: desc,
    };
  }

  private applyEventEffects(event: MatchEvent): void {
    const isHome = event.team === 'home';
    
    switch (event.type) {
      case 'GOAL':
        if (isHome) this.state.homeScore++;
        else this.state.awayScore++;
        this.state.possession = 'neutral';
        this.state.ballPosition = { x: 50, y: 50 };
        break;
      case 'SHOT':
      case 'SAVE':
        this.state.possession = isHome ? 'away' : 'home';
        break;
      case 'PASS':
        this.moveBallTowardsGoal(isHome);
        break;
      case 'FOUL':
      case 'OFFSIDE':
        this.state.possession = isHome ? 'away' : 'home';
        break;
      case 'CORNER':
        this.state.ballPosition = isHome ? { x: 5, y: this.seededRandom() < 0.5 ? 10 : 90 } : { x: 95, y: this.seededRandom() < 0.5 ? 10 : 90 };
        break;
      case 'FREE_KICK':
      case 'PENALTY':
        this.state.ballPosition = isHome ? { x: 80, y: 50 } : { x: 20, y: 50 };
        break;
      case 'KICKOFF':
        this.state.possession = 'home';
        this.state.ballPosition = { x: 50, y: 50 };
        break;
      case 'HALFTIME':
        this.state.half = 2;
        this.state.minute = 45;
        this.state.second = 0;
        this.state.possession = 'away';
        this.state.ballPosition = { x: 50, y: 50 };
        break;
      case 'FULLTIME':
        // Match ends
        break;
    }
  }

  private moveBallTowardsGoal(isHome: boolean): void {
    const dir = isHome ? 1 : -1;
    this.state.ballPosition.x = Math.max(0, Math.min(100, this.state.ballPosition.x + dir * (5 + this.seededRandom() * 10)));
    this.state.ballPosition.y = Math.max(5, Math.min(95, this.state.ballPosition.y + (this.seededRandom() - 0.5) * 20));
    this.state.possession = isHome ? 'home' : 'away';
  }

  private generateCommentary(event: MatchEvent): CommentaryLine {
    const templates = COMMENTARY_TEMPLATES[event.type] || ['{description}'];
    // Use event.id instead of seededRandom() so wall-clock commentary throttling never perturbs match physics RNG.
    const template = templates[Math.abs(event.id) % templates.length];
    
    const teamName = event.team === 'home' ? this.homeTeam.name : this.awayTeam.name;
    const oppName = event.team === 'home' ? this.awayTeam.name : this.homeTeam.name;
    const score = event.team === 'home' ? `${this.state.homeScore}-${this.state.awayScore}` : `${this.state.awayScore}-${this.state.homeScore}`;
    const winner = this.state.homeScore > this.state.awayScore ? this.homeTeam.name : this.awayTeam.name;

    let text = template
      .replace('{homeTeam}', this.homeTeam.name)
      .replace('{awayTeam}', this.awayTeam.name)
      .replace('{team}', teamName)
      .replace('{oppTeam}', oppName)
      .replace('{playerName}', event.playerName || 'un jugador')
      .replace('{playerId}', event.playerId || 'XX')
      .replace('{score}', score)
      .replace('{homeScore}', this.state.homeScore.toString())
      .replace('{awayScore}', this.state.awayScore.toString())
      .replace('{winner}', winner)
      .replace('{description}', event.description);

    // Emotion mapping
    let emotion: CommentaryLine['emotion'] = 'neutral';
    if (event.type === 'GOAL') emotion = 'celebration';
    else if (event.type === 'SHOT' || event.type === 'PENALTY' || event.type === 'FREE_KICK') emotion = 'tense';
    else if (event.type === 'SAVE') emotion = 'tense';
    else if (event.type === 'FOUL' || event.type === 'YELLOW_CARD' || event.type === 'RED_CARD') emotion = 'tense';
    else if (event.type === 'HALFTIME' || event.type === 'FULLTIME') emotion = 'analytical';
    else if (event.type === 'PASS') emotion = 'neutral';

    this.commentaryId++;
    return {
      id: this.commentaryId,
      timestamp: Date.now(),
      eventType: event.type,
      text,
      emotion,
      team: event.team,
      playerName: event.playerName,
    };
  }

  public step(): { event?: MatchEvent; commentary?: CommentaryLine; state: MatchState } {
    const elapsedMinutes = (this.state.half - 1) * 45 + this.state.minute;
    const safeMatchDuration =
      Number.isFinite(this.config.matchDuration) && this.config.matchDuration > 0
        ? this.config.matchDuration
        : 45;
    const maxMinutes = safeMatchDuration * 2;

    if (elapsedMinutes >= maxMinutes) {
      if (this.state.eventLog.length === 0 || this.state.eventLog[this.state.eventLog.length - 1].type !== 'FULLTIME') {
        const event = this.generateEvent('FULLTIME');
        this.state.eventLog.push(event);
        const commentary = this.generateCommentary(event);
        this.state.commentary.push(commentary);
        return { event, commentary, state: { ...this.state } };
      }
      return { state: { ...this.state } };
    }

    // Time progression
    const safeTickRate =
      Number.isFinite(this.config.tickRate) && this.config.tickRate > 0
        ? this.config.tickRate
        : 1000;
    const ticksPerMinute = 60000 / safeTickRate;
    if (this.eventId % Math.max(1, Math.floor(ticksPerMinute / 10)) === 0) {
      this.state.second += 10;
      this.decayStamina();
      if (this.state.second >= 60) {
        this.state.second = 0;
        this.state.minute++;
        if (this.state.minute >= 45 && this.state.half === 1) {
          // Halftime event
          const event = this.generateEvent('HALFTIME');
          this.state.eventLog.push(event);
          const commentary = this.generateCommentary(event);
          this.state.commentary.push(commentary);
          return { event, commentary, state: { ...this.state } };
        }
      }
    }

    // Random event
    const safeEventProb = Number.isFinite(this.config.eventProbability)
      ? Math.max(0, Math.min(100, this.config.eventProbability))
      : 30;
    const safeCommentaryInterval =
      Number.isFinite(this.config.commentaryInterval) && this.config.commentaryInterval >= 0
        ? this.config.commentaryInterval
        : 0;
    if (this.seededRandom() < safeEventProb / 100) {
      const eventType = this.weightedRandomEvent();
      const event = this.generateEvent(eventType);
      this.applyEventEffects(event);
      this.state.eventLog.push(event);

      // Generate commentary at intervals
      const now = Date.now();
      if (now - this.lastCommentaryTime >= safeCommentaryInterval) {
        const commentary = this.generateCommentary(event);
        this.state.commentary.push(commentary);
        this.lastCommentaryTime = now;
        return { event, commentary, state: { ...this.state } };
      }

      return { event, state: { ...this.state } };
    }

    // Ball physics (simple drift)
    this.state.ballPosition.x += this.state.ballVelocity.x * 0.1;
    this.state.ballPosition.y += this.state.ballVelocity.y * 0.1;
    this.state.ballPosition.x = Math.max(0, Math.min(100, this.state.ballPosition.x));
    this.state.ballPosition.y = Math.max(0, Math.min(100, this.state.ballPosition.y));
    this.state.ballVelocity.x *= 0.98;
    this.state.ballVelocity.y *= 0.98;

    return { state: { ...this.state } };
  }

  public getSeed(): number {
    return this.initialSeed;
  }

  /**
   * Computes a deterministic FNV-1a 32-bit digest over seed, final score, and event timeline
   * so identical seeds + initial rosters produce an identical verifiable replay commitment.
   */
  public getReplayDigest(): string {
    const payload = [
      `seed=${this.initialSeed}`,
      `score=${this.state.homeScore}-${this.state.awayScore}`,
      ...this.state.eventLog.map(
        (e) => `${e.id}:${e.minute}:${e.second}:${e.type}:${e.team}:${e.playerId ?? ''}`,
      ),
    ].join('|');
    let hash = 0x811c9dc5;
    for (let i = 0; i < payload.length; i++) {
      hash ^= payload.charCodeAt(i);
      hash = Math.imul(hash, 0x01000193) >>> 0;
    }
    return hash.toString(16).padStart(8, '0');
  }

  /**
   * Builds the canonical Proof-of-Matchday event transcript for the current replay state.
   */
  public buildCanonicalTranscript(): CanonicalTranscriptResult {
    return buildCanonicalEventTranscript({
      seed: this.initialSeed,
      config: resolveEffectiveReplayConfig(this.config),
      events: this.state.eventLog,
    });
  }

  /**
   * Computes the isomorphic SHA-256 hex replay root matching `@goalchain/sdk`
   * (`computeReplayRoot` / `verifyReplayProof`).
   */
  public async computeReplayRoot(): Promise<string> {
    return computeReplayRoot({
      seed: this.initialSeed,
      config: resolveEffectiveReplayConfig(this.config),
      events: this.state.eventLog,
    });
  }

  /**
   * Exports a self-contained verifiable Proof-of-Matchday bundle for the current match state.
   */
  public async exportReplayProof(): Promise<ReplayProofSnapshot> {
    const canonical = this.buildCanonicalTranscript();
    const replayRoot = await sha256Hex(canonical.transcript);
    return {
      version: REPLAY_PROOF_VERSION,
      domain: REPLAY_PROOF_DOMAIN,
      algorithm: 'SHA-256',
      seed: canonical.seed,
      config: canonical.config,
      score: {
        home: this.state.homeScore,
        away: this.state.awayScore,
      },
      eventCount: canonical.eventCount,
      transcriptBytes: canonical.transcriptBytes,
      events: this.state.eventLog.map((e) => ({ ...e })),
      replayRoot,
      legacyDigest: this.getReplayDigest(),
    };
  }

  public getState(): MatchState {
    return { ...this.state };
  }

  public reset(): void {
    this.homeTeam = this.cloneTeam(this.initialHomeTeam);
    this.awayTeam = this.cloneTeam(this.initialAwayTeam);
    this.homeTactic = 'normal';
    this.rngSeed = this.initialSeed;
    this.state = this.initialState();
    this.eventId = 0;
    this.commentaryId = 0;
    this.lastCommentaryTime = 0;
  }
}

export interface ReplayProofSnapshot {
  version: typeof REPLAY_PROOF_VERSION;
  domain: typeof REPLAY_PROOF_DOMAIN;
  algorithm: 'SHA-256';
  seed: number;
  config: NormalizedReplayConfig;
  score: ReplayScore;
  eventCount: number;
  transcriptBytes: number;
  events: MatchEvent[];
  replayRoot: string;
  legacyDigest: string;
}

// ============================================================================
// Proof-of-Matchday: Isomorphic Canonical Event Transcript & SHA-256 Verifier
// Matches `goalchain-sdk/src/replayProof.ts` byte-for-byte with zero external deps.
// ============================================================================

export const REPLAY_PROOF_VERSION = 1 as const;
export const REPLAY_PROOF_DOMAIN = 'goalchain:proof-of-matchday:v1' as const;
export const MAX_REPLAY_EVENTS = 100_000;
export const MAX_UINT32 = 0xffff_ffff;

/** Max chars of a malformed `expectedRoot` echoed back in diagnostics (prevents reflection amplification). */
export const MAX_REPORTED_ROOT_PREVIEW = 80;

const SHA256_HEX_RE = /^[0-9a-f]{64}$/i;
const CANONICAL_ESCAPE_RE = /[%:\r\n\0]/g;
/**
 * Unpaired UTF-16 surrogates are silently replaced by U+FFFD inside `TextEncoder`, so
 * `"p\uD800"` and `"p\uFFFD"` would hash to the same bytes (canonicalization collision).
 * Canonical string fields must therefore be well-formed Unicode.
 */
const LONE_SURROGATE_RE = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/;

export interface ReplayConfigInput {
  matchDuration?: number;
  tickRate?: number;
  eventProbability?: number;
  commentaryInterval?: number;
  seed?: number;
}

export interface NormalizedReplayConfig {
  matchDuration: number;
  tickRate: number;
  eventProbability: number;
}

export interface ReplayEventInput {
  id: number;
  tick?: number;
  minute?: number;
  second?: number;
  type: string;
  team: 'home' | 'away' | string;
  playerId?: string | null;
}

export interface ReplayProofInput {
  seed: number;
  config?: ReplayConfigInput | null;
  events: readonly ReplayEventInput[];
}

export interface VerifyReplayProofInput extends ReplayProofInput {
  expectedRoot: string;
  /** Optional claimed final score; rejected with `score_mismatch` unless it equals the GOAL-derived score. */
  expectedScore?: ReplayScore | null;
}

export interface CanonicalTranscriptResult {
  version: typeof REPLAY_PROOF_VERSION;
  domain: typeof REPLAY_PROOF_DOMAIN;
  seed: number;
  config: NormalizedReplayConfig;
  eventCount: number;
  lines: string[];
  transcript: string;
  transcriptBytes: number;
}

export type ReplayVerificationReason =
  | 'verified'
  | 'root_mismatch'
  | 'score_mismatch'
  | 'invalid_expected_root'
  | 'invalid_input';

export interface ReplayScore {
  home: number;
  away: number;
}

export interface ReplayProofVerification {
  valid: boolean;
  reason: ReplayVerificationReason;
  computedRoot: string | null;
  expectedRoot: string | null;
  eventCount: number;
  transcriptBytes: number;
  /**
   * Score derived from the committed `GOAL` events. The SHA-256 root binds this score;
   * any out-of-band `score` field in a proof bundle is NOT bound and must be ignored
   * unless it matches `derivedScore` (see `expectedScore`).
   */
  derivedScore: ReplayScore | null;
  error?: string;
}

export interface ReplayProofCommitment {
  version: typeof REPLAY_PROOF_VERSION;
  domain: typeof REPLAY_PROOF_DOMAIN;
  algorithm: 'SHA-256';
  seed: number;
  config: NormalizedReplayConfig;
  eventCount: number;
  transcriptBytes: number;
  replayRoot: string;
  replayRootBytes: Uint8Array;
}

/**
 * Injective percent-encoding for canonical field delimiters (`%`, `:`, CR, LF, NUL).
 * Normal identifiers like `home_9` or `LIONEL_SATOSHI` pass through verbatim while
 * adversarial delimiter/newline injections cannot forge second-preimage collisions.
 */
function encodeCanonicalField(value: string): string {
  return value.replace(
    CANONICAL_ESCAPE_RE,
    (ch) => '%' + ch.charCodeAt(0).toString(16).toUpperCase().padStart(2, '0'),
  );
}

function normalizeFiniteNumber(value: number): number {
  return Object.is(value, -0) ? 0 : value;
}

/**
 * Validates a canonical string field: correct type, bounded length, and well-formed
 * UTF-16 (no unpaired surrogates that `TextEncoder` would collapse into U+FFFD).
 */
function assertCanonicalString(
  value: unknown,
  field: string,
  maxLength: number,
  allowEmpty: boolean,
): string {
  if (typeof value !== 'string' || value.length > maxLength || (!allowEmpty && value.length === 0)) {
    throw new RangeError(
      `Invalid ${field}: expected ${allowEmpty ? '' : 'non-empty '}string (<= ${maxLength} chars)`,
    );
  }
  if (LONE_SURROGATE_RE.test(value)) {
    throw new RangeError(`Invalid ${field}: contains unpaired UTF-16 surrogate (not well-formed Unicode)`);
  }
  return value;
}

function readOwn(obj: object, key: string): unknown {
  return Object.prototype.hasOwnProperty.call(obj, key)
    ? (obj as Record<string, unknown>)[key]
    : undefined;
}

function assertConfigObject(config: unknown): Record<string, unknown> {
  if (config !== undefined && config !== null && (typeof config !== 'object' || Array.isArray(config))) {
    throw new TypeError('Invalid replay config: expected plain object or undefined');
  }
  return (config ?? {}) as Record<string, unknown>;
}

/**
 * Validates and normalizes a uint32 deterministic RNG seed.
 */
export function normalizeReplaySeed(seed: unknown): number {
  if (
    typeof seed !== 'number' ||
    !Number.isInteger(seed) ||
    seed < 0 ||
    seed > MAX_UINT32
  ) {
    throw new RangeError(
      `Invalid replay seed: expected uint32 integer in [0, ${MAX_UINT32}]`,
    );
  }
  return seed >>> 0;
}

export const DEFAULT_REPLAY_CONFIG: Readonly<NormalizedReplayConfig> = Object.freeze({
  matchDuration: 45,
  tickRate: 1000,
  eventProbability: 30,
});

function strictConfigNumber(
  raw: Record<string, unknown>,
  key: keyof NormalizedReplayConfig,
  isValid: (v: number) => boolean,
  rule: string,
): number {
  const value = readOwn(raw, key);
  if (value === undefined) return DEFAULT_REPLAY_CONFIG[key];
  if (typeof value !== 'number' || !Number.isFinite(value) || !isValid(value)) {
    throw new RangeError(`Invalid replay config.${key}: expected finite number ${rule}`);
  }
  return normalizeFiniteNumber(value);
}

/**
 * STRICT canonical normalization of the simulation configuration fields that affect
 * match determinism (used by every transcript / verification path).
 *
 * - Absent fields take `DEFAULT_REPLAY_CONFIG` values (semantic equivalence by design).
 * - Present-but-invalid fields (NaN, ±Infinity, non-number, out of range) THROW instead of
 *   being silently defaulted/clamped, so `{ matchDuration: -5 }` can never alias a proof
 *   committed with `{ matchDuration: 45 }` (config aliasing / non-canonical acceptance).
 * - Only own properties are read (inherited / prototype-polluted keys are ignored).
 * - UI-only throttling (`commentaryInterval`) is excluded so presentation intervals never
 *   alter cryptographic matchday proofs.
 *
 * Engines that tolerate sloppy runtime config must first map it through
 * `resolveEffectiveReplayConfig()` and commit to that effective config.
 */
export function normalizeReplayConfig(
  config?: ReplayConfigInput | null,
): NormalizedReplayConfig {
  const raw = assertConfigObject(config);
  return {
    matchDuration: strictConfigNumber(raw, 'matchDuration', (v) => v > 0, '> 0'),
    tickRate: strictConfigNumber(raw, 'tickRate', (v) => v > 0, '> 0'),
    eventProbability: strictConfigNumber(
      raw,
      'eventProbability',
      (v) => v >= 0 && v <= 100,
      'in [0, 100]',
    ),
  };
}

/**
 * LENIENT mapping from a raw runtime `SimConfig` to the configuration the simulation
 * engine ACTUALLY executes with (mirrors `SimEngine.step()` fallbacks: invalid duration
 * -> 45, invalid tick rate -> 1000, probability clamped to [0, 100], NaN -> 30).
 * The result always passes strict `normalizeReplayConfig()`.
 */
export function resolveEffectiveReplayConfig(
  config?: ReplayConfigInput | null,
): NormalizedReplayConfig {
  const raw = assertConfigObject(config);
  const md = readOwn(raw, 'matchDuration');
  const tr = readOwn(raw, 'tickRate');
  const ep = readOwn(raw, 'eventProbability');
  return {
    matchDuration:
      typeof md === 'number' && Number.isFinite(md) && md > 0
        ? normalizeFiniteNumber(md)
        : DEFAULT_REPLAY_CONFIG.matchDuration,
    tickRate:
      typeof tr === 'number' && Number.isFinite(tr) && tr > 0
        ? normalizeFiniteNumber(tr)
        : DEFAULT_REPLAY_CONFIG.tickRate,
    eventProbability:
      typeof ep === 'number' && Number.isFinite(ep)
        ? normalizeFiniteNumber(Math.max(0, Math.min(100, ep)))
        : DEFAULT_REPLAY_CONFIG.eventProbability,
  };
}

/**
 * Derives the final score bound by a transcript (count of `GOAL` events per team).
 */
export function deriveReplayScore(events: readonly ReplayEventInput[]): ReplayScore {
  let home = 0;
  let away = 0;
  for (const e of events) {
    if (e && e.type === 'GOAL') {
      if (e.team === 'home') home++;
      else if (e.team === 'away') away++;
    }
  }
  return { home, away };
}

/**
 * Resolves the canonical integer tick for a match event:
 * - Uses explicit non-negative integer `tick` when supplied (and enforces parity if `minute`/`second` also exist).
 * - Otherwise derives exact match seconds `minute * 60 + second` with strict `0 <= second <= 59`.
 */
export function resolveCanonicalEventTick(event: ReplayEventInput): number {
  const hasTick = event.tick !== undefined;
  const hasMinute = event.minute !== undefined;
  const hasSecond = event.second !== undefined;

  let clockTick: number | null = null;
  if (hasMinute || hasSecond) {
    if (
      typeof event.minute !== 'number' ||
      !Number.isSafeInteger(event.minute) ||
      event.minute < 0
    ) {
      throw new RangeError('Invalid event.minute: expected non-negative safe integer');
    }
    if (
      typeof event.second !== 'number' ||
      !Number.isSafeInteger(event.second) ||
      event.second < 0 ||
      event.second > 59
    ) {
      throw new RangeError('Invalid event.second: expected integer in [0, 59]');
    }
    clockTick = event.minute * 60 + event.second;
  }

  if (hasTick) {
    if (
      typeof event.tick !== 'number' ||
      !Number.isSafeInteger(event.tick) ||
      event.tick < 0
    ) {
      throw new RangeError('Invalid event.tick: expected non-negative safe integer');
    }
    if (clockTick !== null && event.tick !== clockTick) {
      throw new RangeError(
        `Inconsistent event timing: tick (${event.tick}) !== minute*60+second (${clockTick})`,
      );
    }
    return event.tick;
  }

  if (clockTick === null) {
    throw new RangeError('Event must provide either `tick` or both `minute` and `second`');
  }
  return clockTick;
}

/**
 * Formats a single match event into the canonical `id:tick:type:team:playerId` record.
 */
export function formatCanonicalEventLine(rawEvent: ReplayEventInput): string {
  if (!rawEvent || typeof rawEvent !== 'object' || Array.isArray(rawEvent)) {
    throw new TypeError('Replay event must be an object');
  }
  // Single-read snapshot: every field is read exactly once, so accessor/Proxy inputs cannot
  // pass validation with one value and be serialized with another (TOCTOU line injection).
  const event: ReplayEventInput = {
    id: rawEvent.id,
    tick: rawEvent.tick,
    minute: rawEvent.minute,
    second: rawEvent.second,
    type: rawEvent.type,
    team: rawEvent.team,
    playerId: rawEvent.playerId,
  };
  if (
    typeof event.id !== 'number' ||
    !Number.isSafeInteger(event.id) ||
    event.id < 0
  ) {
    throw new RangeError('Invalid event.id: expected non-negative safe integer');
  }

  const tick = resolveCanonicalEventTick(event);

  const type = assertCanonicalString(event.type, 'event.type', 64, false);
  if (event.team !== 'home' && event.team !== 'away') {
    throw new RangeError('Invalid event.team: expected "home" or "away"');
  }

  // Canonical equivalence: `undefined`, `null`, and `''` all mean "no player" and encode as ''.
  let playerId = '';
  if (event.playerId !== undefined && event.playerId !== null) {
    playerId = encodeCanonicalField(
      assertCanonicalString(event.playerId, 'event.playerId', 128, true),
    );
  }

  return `${event.id}:${tick}:${encodeCanonicalField(type)}:${event.team}:${playerId}`;
}

/**
 * Builds the deterministic canonical Proof-of-Matchday transcript over
 * `{ seed, config, events }`.
 */
export function buildCanonicalEventTranscript(
  input: ReplayProofInput,
): CanonicalTranscriptResult {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    throw new TypeError('Replay proof input must be an object');
  }
  const seed = normalizeReplaySeed(input.seed);
  const config = normalizeReplayConfig(input.config);
  if (!Array.isArray(input.events)) {
    throw new TypeError('Replay proof events must be an array');
  }
  if (input.events.length > MAX_REPLAY_EVENTS) {
    throw new RangeError(
      `Replay event count (${input.events.length}) exceeds MAX_REPLAY_EVENTS (${MAX_REPLAY_EVENTS})`,
    );
  }

  const lines: string[] = [];
  for (let i = 0; i < input.events.length; i++) {
    lines.push(formatCanonicalEventLine(input.events[i]));
  }
  const transcript = [
    REPLAY_PROOF_DOMAIN,
    `seed=${seed}`,
    `cfg=${config.matchDuration}:${config.tickRate}:${config.eventProbability}`,
    `events=${lines.length}`,
    ...lines,
  ].join('\n');

  const transcriptBytes = new TextEncoder().encode(transcript).byteLength;

  return {
    version: REPLAY_PROOF_VERSION,
    domain: REPLAY_PROOF_DOMAIN,
    seed,
    config,
    eventCount: lines.length,
    lines,
    transcript,
    transcriptBytes,
  };
}

function bytesToHex(bytes: Uint8Array): string {
  let out = '';
  for (let i = 0; i < bytes.length; i++) {
    out += bytes[i].toString(16).padStart(2, '0');
  }
  return out;
}

/**
 * Converts a validated 64-char SHA-256 hex digest into a 32-byte Uint8Array
 * suitable for Solana Devnet `[u8; 32]` account commitments.
 */
export function hexToBytes32(hex: string): Uint8Array {
  if (!isValidReplayRoot(hex)) {
    throw new RangeError('Expected 64-character hex SHA-256 digest');
  }
  const normalized = hex.toLowerCase();
  const out = new Uint8Array(32);
  for (let i = 0; i < 32; i++) {
    out[i] = parseInt(normalized.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

/**
 * Checks whether a value is a well-formed 64-character SHA-256 hex string.
 */
export function isValidReplayRoot(value: unknown): value is string {
  return typeof value === 'string' && SHA256_HEX_RE.test(value);
}

/**
 * Constant-time comparison of two equal-length hex digests (browser & Node safe).
 */
export function constantTimeEqualHex(a: string, b: string): boolean {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) {
    return false;
  }
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

/**
 * Isomorphic zero-dependency SHA-256 hex digest:
 * uses WebCrypto SubtleCrypto when available (Browser, WebWorker, Node 19+)
 * and falls back cleanly to `node:crypto` on Node environments without WebCrypto.
 */
export async function sha256Hex(input: string): Promise<string> {
  if (typeof input !== 'string') {
    throw new TypeError('sha256Hex input must be a string');
  }
  const bytes = new TextEncoder().encode(input);
  const subtle = globalThis.crypto?.subtle;
  if (subtle && typeof subtle.digest === 'function') {
    const digestBuffer = await subtle.digest('SHA-256', bytes);
    return bytesToHex(new Uint8Array(digestBuffer));
  }

  // Indirection avoids static bundler resolution errors for browser/WebWorker builds.
  const nodeCryptoSpec = 'node:' + 'crypto';
  const nodeCrypto = (await import(/* @vite-ignore */ nodeCryptoSpec)) as {
    createHash: (alg: string) => {
      update: (data: Uint8Array) => { digest: (enc: 'hex') => string };
    };
  };
  return nodeCrypto.createHash('sha256').update(bytes).digest('hex');
}

/**
 * Computes the canonical SHA-256 hex replay root for `{ seed, config, events }`.
 */
export async function computeReplayRoot(input: ReplayProofInput): Promise<string> {
  const { transcript } = buildCanonicalEventTranscript(input);
  return sha256Hex(transcript);
}

/**
 * Builds a complete replay proof commitment including 32-byte digest bytes.
 */
export async function createReplayProofCommitment(
  input: ReplayProofInput,
): Promise<ReplayProofCommitment> {
  const canonical = buildCanonicalEventTranscript(input);
  const replayRoot = await sha256Hex(canonical.transcript);
  return {
    version: REPLAY_PROOF_VERSION,
    domain: REPLAY_PROOF_DOMAIN,
    algorithm: 'SHA-256',
    seed: canonical.seed,
    config: canonical.config,
    eventCount: canonical.eventCount,
    transcriptBytes: canonical.transcriptBytes,
    replayRoot,
    replayRootBytes: hexToBytes32(replayRoot),
  };
}

function deriveScoreFromCanonicalLines(lines: readonly string[]): ReplayScore {
  let home = 0;
  let away = 0;
  for (const line of lines) {
    // Canonical line: <id>:<tick>:<type>:<team>:<playerId> — `type` is percent-encoded, so
    // fields [2] and [3] are always delimiter-free.
    const parts = line.split(':');
    if (parts[2] === 'GOAL') {
      if (parts[3] === 'home') home++;
      else if (parts[3] === 'away') away++;
    }
  }
  return { home, away };
}

function failedVerification(
  reason: Exclude<ReplayVerificationReason, 'verified'>,
  error: string,
  partial: Partial<ReplayProofVerification> = {},
): ReplayProofVerification {
  return {
    valid: false,
    reason,
    computedRoot: null,
    expectedRoot: null,
    eventCount: 0,
    transcriptBytes: 0,
    derivedScore: null,
    error,
    ...partial,
  };
}

function isScoreShape(value: unknown): value is ReplayScore {
  return (
    !!value &&
    typeof value === 'object' &&
    !Array.isArray(value) &&
    Number.isSafeInteger((value as ReplayScore).home) &&
    Number.isSafeInteger((value as ReplayScore).away) &&
    (value as ReplayScore).home >= 0 &&
    (value as ReplayScore).away >= 0
  );
}

/**
 * Verifies a Proof-of-Matchday claim `{ seed, config, events, expectedRoot, expectedScore? }`
 * using constant-time SHA-256 root comparison.
 *
 * Never throws (including on hostile getters / Proxies / non-object payloads); always
 * returns a structured diagnostic result. Malformed `expectedRoot` values are echoed back
 * truncated to `MAX_REPORTED_ROOT_PREVIEW` chars to avoid reflection amplification.
 */
export async function verifyReplayProof(
  input: VerifyReplayProofInput,
): Promise<ReplayProofVerification> {
  try {
    if (!input || typeof input !== 'object' || Array.isArray(input)) {
      return failedVerification('invalid_input', 'Verification payload must be an object');
    }

    const rawExpected: unknown = input.expectedRoot;
    const rawEvents: unknown = input.events;
    const reportedCount = Array.isArray(rawEvents) ? rawEvents.length : 0;

    if (!isValidReplayRoot(rawExpected)) {
      return failedVerification(
        'invalid_expected_root',
        'expectedRoot must be a 64-character hexadecimal SHA-256 digest',
        {
          expectedRoot:
            typeof rawExpected === 'string' ? rawExpected.slice(0, MAX_REPORTED_ROOT_PREVIEW) : null,
          eventCount: reportedCount,
        },
      );
    }

    const normalizedExpected = rawExpected.toLowerCase();
    const rawExpectedScore: unknown = input.expectedScore;
    if (rawExpectedScore !== undefined && rawExpectedScore !== null && !isScoreShape(rawExpectedScore)) {
      return failedVerification(
        'invalid_input',
        'expectedScore must be { home, away } with non-negative safe integers',
        { expectedRoot: normalizedExpected, eventCount: reportedCount },
      );
    }

    let canonical: CanonicalTranscriptResult;
    try {
      canonical = buildCanonicalEventTranscript({
        seed: input.seed,
        config: input.config,
        events: rawEvents as readonly ReplayEventInput[],
      });
    } catch (err) {
      return failedVerification(
        'invalid_input',
        err instanceof Error ? err.message : String(err),
        { expectedRoot: normalizedExpected, eventCount: reportedCount },
      );
    }

    const computedRoot = await sha256Hex(canonical.transcript);
    const rootMatch = constantTimeEqualHex(computedRoot, normalizedExpected);
    // Derive the score from the already-validated canonical lines (not a second read of
    // caller objects), so the reported score is exactly what the root commits to.
    const derivedScore = deriveScoreFromCanonicalLines(canonical.lines);
    const scoreMatch =
      !isScoreShape(rawExpectedScore) ||
      (rawExpectedScore.home === derivedScore.home && rawExpectedScore.away === derivedScore.away);

    const base = {
      computedRoot,
      expectedRoot: normalizedExpected,
      eventCount: canonical.eventCount,
      transcriptBytes: canonical.transcriptBytes,
      derivedScore,
    };
    if (!rootMatch) {
      return { valid: false, reason: 'root_mismatch', ...base };
    }
    if (!scoreMatch) {
      return {
        valid: false,
        reason: 'score_mismatch',
        ...base,
        error: `expectedScore does not match GOAL-derived score ${derivedScore.home}-${derivedScore.away}`,
      };
    }
    return { valid: true, reason: 'verified', ...base };
  } catch (err) {
    return failedVerification(
      'invalid_input',
      `Verification aborted: ${err instanceof Error ? err.message : String(err)}`,
    );
  }
}