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
      config: this.config,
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
      config: this.config,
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

// ============================================================================
// Proof-of-Matchday: Isomorphic Canonical Event Transcript & SHA-256 Verifier
// Matches `goalchain-sdk/src/replayProof.ts` byte-for-byte with zero external deps.
// ============================================================================

export const REPLAY_PROOF_VERSION = 1 as const;
export const REPLAY_PROOF_DOMAIN = 'goalchain:proof-of-matchday:v1' as const;
export const MAX_REPLAY_EVENTS = 100_000;
const MAX_UINT32 = 0xffff_ffff;
const SHA256_HEX_RE = /^[0-9a-f]{64}$/i;
const CANONICAL_ESCAPE_RE = /[%:\r\n\0]/g;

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
  | 'invalid_expected_root'
  | 'invalid_input';

export interface ReplayProofVerification {
  valid: boolean;
  reason: ReplayVerificationReason;
  computedRoot: string | null;
  expectedRoot: string | null;
  eventCount: number;
  transcriptBytes: number;
  error?: string;
}

export interface ReplayProofSnapshot {
  version: typeof REPLAY_PROOF_VERSION;
  domain: typeof REPLAY_PROOF_DOMAIN;
  algorithm: 'SHA-256';
  seed: number;
  config: NormalizedReplayConfig;
  score: { home: number; away: number };
  eventCount: number;
  transcriptBytes: number;
  events: MatchEvent[];
  replayRoot: string;
  legacyDigest: string;
}

function encodeCanonicalField(value: string): string {
  return value.replace(
    CANONICAL_ESCAPE_RE,
    (ch) => '%' + ch.charCodeAt(0).toString(16).toUpperCase().padStart(2, '0'),
  );
}

function normalizeFiniteNumber(value: number): number {
  return Object.is(value, -0) ? 0 : value;
}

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

export function normalizeReplayConfig(
  config?: ReplayConfigInput | null,
): NormalizedReplayConfig {
  if (
    config !== undefined &&
    config !== null &&
    (typeof config !== 'object' || Array.isArray(config))
  ) {
    throw new TypeError('Invalid replay config: expected plain object or undefined');
  }
  const raw = config ?? {};
  const matchDuration =
    typeof raw.matchDuration === 'number' &&
    Number.isFinite(raw.matchDuration) &&
    raw.matchDuration > 0
      ? normalizeFiniteNumber(raw.matchDuration)
      : 45;

  const tickRate =
    typeof raw.tickRate === 'number' &&
    Number.isFinite(raw.tickRate) &&
    raw.tickRate > 0
      ? normalizeFiniteNumber(raw.tickRate)
      : 1000;

  const eventProbability =
    typeof raw.eventProbability === 'number' && Number.isFinite(raw.eventProbability)
      ? normalizeFiniteNumber(Math.max(0, Math.min(100, raw.eventProbability)))
      : 30;

  return { matchDuration, tickRate, eventProbability };
}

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

export function formatCanonicalEventLine(event: ReplayEventInput): string {
  if (!event || typeof event !== 'object' || Array.isArray(event)) {
    throw new TypeError('Replay event must be an object');
  }
  if (
    typeof event.id !== 'number' ||
    !Number.isSafeInteger(event.id) ||
    event.id < 0
  ) {
    throw new RangeError('Invalid event.id: expected non-negative safe integer');
  }

  const tick = resolveCanonicalEventTick(event);

  if (typeof event.type !== 'string' || event.type.length === 0 || event.type.length > 64) {
    throw new RangeError('Invalid event.type: expected non-empty string (<= 64 chars)');
  }
  if (event.team !== 'home' && event.team !== 'away') {
    throw new RangeError('Invalid event.team: expected "home" or "away"');
  }

  let playerId = '';
  if (event.playerId !== undefined && event.playerId !== null) {
    if (typeof event.playerId !== 'string' || event.playerId.length > 128) {
      throw new RangeError('Invalid event.playerId: expected string (<= 128 chars)');
    }
    playerId = encodeCanonicalField(event.playerId);
  }

  return `${event.id}:${tick}:${encodeCanonicalField(event.type)}:${event.team}:${playerId}`;
}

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

export function isValidReplayRoot(value: unknown): value is string {
  return typeof value === 'string' && SHA256_HEX_RE.test(value);
}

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

  const nodeCryptoSpec = 'node:' + 'crypto';
  const nodeCrypto = (await import(/* @vite-ignore */ nodeCryptoSpec)) as {
    createHash: (alg: string) => {
      update: (data: Uint8Array) => { digest: (enc: 'hex') => string };
    };
  };
  return nodeCrypto.createHash('sha256').update(bytes).digest('hex');
}

export async function computeReplayRoot(input: ReplayProofInput): Promise<string> {
  const { transcript } = buildCanonicalEventTranscript(input);
  return sha256Hex(transcript);
}

export async function verifyReplayProof(
  input: VerifyReplayProofInput,
): Promise<ReplayProofVerification> {
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    return {
      valid: false,
      reason: 'invalid_input',
      computedRoot: null,
      expectedRoot: null,
      eventCount: 0,
      transcriptBytes: 0,
      error: 'Verification payload must be an object',
    };
  }

  if (!isValidReplayRoot(input.expectedRoot)) {
    return {
      valid: false,
      reason: 'invalid_expected_root',
      computedRoot: null,
      expectedRoot: typeof input.expectedRoot === 'string' ? input.expectedRoot : null,
      eventCount: Array.isArray(input.events) ? input.events.length : 0,
      transcriptBytes: 0,
      error: 'expectedRoot must be a 64-character hexadecimal SHA-256 digest',
    };
  }

  const normalizedExpected = input.expectedRoot.toLowerCase();
  let canonical: CanonicalTranscriptResult;
  try {
    canonical = buildCanonicalEventTranscript({
      seed: input.seed,
      config: input.config,
      events: input.events,
    });
  } catch (err) {
    return {
      valid: false,
      reason: 'invalid_input',
      computedRoot: null,
      expectedRoot: normalizedExpected,
      eventCount: Array.isArray(input.events) ? input.events.length : 0,
      transcriptBytes: 0,
      error: err instanceof Error ? err.message : String(err),
    };
  }

  const computedRoot = await sha256Hex(canonical.transcript);
  const match = constantTimeEqualHex(computedRoot, normalizedExpected);

  return {
    valid: match,
    reason: match ? 'verified' : 'root_mismatch',
    computedRoot,
    expectedRoot: normalizedExpected,
    eventCount: canonical.eventCount,
    transcriptBytes: canonical.transcriptBytes,
  };
}