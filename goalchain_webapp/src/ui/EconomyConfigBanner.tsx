import React, { useEffect, useState } from 'react';
import { fetchEconomyConfig } from '../lib/economyClient';
import { useTranslation } from '../i18n/index';
import type { TranslationKeys } from '../i18n/translations';

interface CanonicalConfig {
  config_version?: string;
  core_parameters?: {
    max_fee_bps?: number;
    [key: string]: unknown;
  };
  [key: string]: unknown;
}

interface OnchainConfig {
  feeBps?: number;
  feeBurnBps?: number;
  feeJackpotBps?: number;
  maxStartersPerManager?: number;
  [key: string]: unknown;
}

// A drift finding is kept as an i18n key + params (not a rendered string) so
// the reason text follows the app language like the rest of the UI chrome.
type DriftReason = {
  key:
    | 'economy_banner_drift_fee_bps'
    | 'economy_banner_drift_starters'
    | 'economy_banner_drift_fee_split';
  params: Record<string, string | number>;
};

export function EconomyConfigBanner() {
  const { t } = useTranslation();
  const [version, setVersion] = useState<string | null>(null);
  const [drift, setDrift] = useState<boolean | null>(null);
  const [driftReasons, setDriftReasons] = useState<DriftReason[]>([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const ac = new AbortController();
    fetchEconomyConfig(ac.signal)
      .then((cfg) => {
        const canonical = (cfg.canonicalConfig ?? cfg.canonical_config) as CanonicalConfig | undefined;
        const configVersion = canonical?.config_version ?? cfg.config_version ?? 'v1.0.0-p0';
        setVersion(configVersion);

        const onchain = cfg.onchainConfig as OnchainConfig | undefined;
        const reasons: DriftReason[] = [];

        if (canonical && onchain) {
          // 1. Validar max_fee_bps
          const maxFeeBps = Number(canonical.core_parameters?.max_fee_bps ?? 0);
          const feeBps = Number(onchain.feeBps ?? 0);
          if (maxFeeBps > 0 && feeBps > maxFeeBps) {
            reasons.push({
              key: 'economy_banner_drift_fee_bps',
              params: { feeBps, maxFeeBps },
            });
          }

          // 2. Validar maxStartersPerManager
          const maxStarters = Number(onchain.maxStartersPerManager ?? 0);
          if (maxStarters !== 11) {
            reasons.push({
              key: 'economy_banner_drift_starters',
              params: { maxStarters },
            });
          }

          // 3. Validar fee split sum
          const feeBurn = Number(onchain.feeBurnBps ?? 0);
          const feeJackpot = Number(onchain.feeJackpotBps ?? 0);
          if (feeBurn + feeJackpot > 10000) {
            reasons.push({
              key: 'economy_banner_drift_fee_split',
              params: { feeBurn, feeJackpot },
            });
          }
        }

        setDriftReasons(reasons);
        setDrift(reasons.length > 0);
        setFailed(false);
      })
      .catch((e: Error) => {
        if (e.name !== 'AbortError') {
          setFailed(true);
        }
      });
    return () => ac.abort();
  }, []);

  if (failed) {
    return (
      <div className="economy-banner economy-banner--warn glass-card" role="status">
        {t('economy_banner_error')}
      </div>
    );
  }

  // Loading keeps the banner's slot reserved (same min-height as the settled
  // states) so the welcome hero never shifts when the fetch resolves — the
  // async mount was the single layout-shift source on /dashboard (CLS 0.117).
  if (!version) {
    return <div className="economy-banner economy-banner--loading glass-card" aria-hidden="true" />;
  }

  return (
    <div
      className={`economy-banner glass-card ${drift ? 'economy-banner--drift' : 'economy-banner--ok'}`}
      role="status"
      style={{
        padding: '0.8rem 1.2rem',
        borderRadius: '10px',
        border: drift ? '1px solid rgba(255, 75, 75, 0.35)' : '1px solid rgba(20, 241, 149, 0.35)',
        background: drift ? 'rgba(255, 75, 75, 0.08)' : 'rgba(20, 241, 149, 0.08)',
        color: drift ? '#ff9ea8' : '#14f195',
        fontSize: '0.85rem',
        textAlign: 'left',
        marginBottom: '1rem',
        display: 'flex',
        flexDirection: 'column',
        gap: '4px',
        boxShadow: '0 4px 12px rgba(0, 0, 0, 0.15)'
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <strong>{t('economy_banner_title')}</strong> · {t('economy_banner_version', { version })}
        {drift ? (
          <span style={{ fontWeight: 'bold' }}>{t('economy_banner_drift')}</span>
        ) : (
          <span>{t('economy_banner_aligned')}</span>
        )}
      </div>
      {drift && driftReasons.length > 0 && (
        <ul style={{ margin: '4px 0 0 1rem', padding: 0, fontSize: '0.78rem', color: '#ffc1cc' }}>
          {driftReasons.map((r) => (
            <li key={r.key}>{t(r.key, r.params)}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
