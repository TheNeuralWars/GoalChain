import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { EconomyConfigBanner } from './EconomyConfigBanner';
import { OpsStatusPanel } from './OpsStatusPanel';
import { SimulationBadge } from '../components/SimulationBadge';
import { useUser } from '../contexts/UserContext';
import { useTranslation } from '../i18n/index';
import {
  GENESIS_PLAYERS_TOTAL,
  SAGA_BOOKS_TOTAL,
  SAGA_CHAPTERS_TOTAL,
} from '../config/publicFacts';


export function DashboardGrid() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { user } = useUser();
  const [showOpsConsole, setShowOpsConsole] = useState(false);

  return (
    <div className="inicio-portal">
      <EconomyConfigBanner />
      {/* Welcome Hero Banner */}
      <div className="welcome-hero glass-card portal-fade-in">
        <div className="welcome-hero-content">
          <div className="welcome-hero-badge">🏆 SPORTSFI PROTOCOL V2.0</div>
          <h2>
            {user ? (
              <>
                {t('dashboard_welcome', { avatar: user.avatar, username: user.username })}
              </>
            ) : (
              t('dashboard_welcome_default')
            )}
          </h2>
          <p className="welcome-hero-sub">
            {t('dashboard_description')}
          </p>
          {!user && (
            <Link to="/club" className="btn-neon-green welcome-hero-btn">
              {t('dashboard_setup')}
            </Link>
          )}
        </div>
        <div className="welcome-hero-stats">
          {/* Real, gate-verified product facts (npm run check:dashboard-facts)
              linking into the two public funnels — never placeholder numbers. */}
          <Link to="/coleccion" className="hero-stat-box">
            <span className="hero-stat-val">{GENESIS_PLAYERS_TOTAL}</span>
            <span className="hero-stat-label">{t('dashboard_stat_players')}</span>
          </Link>
          <Link to="/reader" className="hero-stat-box">
            <span className="hero-stat-val">{SAGA_BOOKS_TOTAL}</span>
            <span className="hero-stat-label">{t('dashboard_stat_books')}</span>
          </Link>
          <Link to="/reader" className="hero-stat-box">
            <span className="hero-stat-val">{SAGA_CHAPTERS_TOTAL}</span>
            <span className="hero-stat-label">{t('dashboard_stat_chapters')}</span>
          </Link>
        </div>
      </div>

      {/* Ops Console Toggle */}
      <div className="ops-console-toggle">
        <button
          onClick={() => setShowOpsConsole(!showOpsConsole)}
          className="btn-neon-purple"
          style={{ display: 'flex', alignItems: 'center', gap: '8px' }}
        >
          {showOpsConsole ? t('dashboard_hide_console') : t('dashboard_show_console')}
          <SimulationBadge />
        </button>
      </div>

      {showOpsConsole && (
        <OpsStatusPanel />
      )}

      {/* Quick Access Grid */}
      <div className="quick-access-grid">
        <div className="quick-access-card glass-card" onClick={() => navigate('/club')}>
          <div className="quick-access-icon">🏟️</div>
          <h3>{t('dashboard_club')}</h3>
          <p>{t('dashboard_club_description')}</p>
        </div>
        <div className="quick-access-card glass-card" onClick={() => navigate('/estadio')}>
          <div className="quick-access-icon">⚽</div>
          <h3>{t('dashboard_stadium')}</h3>
          <p>{t('dashboard_stadium_description')}</p>
        </div>
        <div className="quick-access-card glass-card" onClick={() => navigate('/defi')}>
          <div className="quick-access-icon">💰</div>
          <h3>{t('dashboard_defi')}</h3>
          <p>{t('dashboard_defi_description')}</p>
        </div>
        <div className="quick-access-card glass-card" onClick={() => navigate('/staking')}>
          <div className="quick-access-icon">🔄</div>
          <h3>{t('dashboard_staking')}</h3>
          <p>{t('dashboard_staking_description')}</p>
        </div>
      </div>
    </div>
  );
}