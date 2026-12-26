import React, { useEffect, useMemo, useRef, useState } from 'react';
import { LayeredNftCard, PlayerRow } from './LayeredNftCard';
import { useTranslation } from '../i18n/index';

// Windowed rendering (auto-improve 2026-12-26): the gallery holds 528 layered
// cards; rendering them all at once cost 23.6 MB and a 56 s main-thread block
// on /coleccion. Only this many cards exist in the DOM at a time; more load as
// the end of the grid scrolls near the viewport (or via the Load more button).
export const GALLERY_PAGE_SIZE = 24;

export const GenesisCollectionGallery: React.FC = () => {
  const { t } = useTranslation();
  const [players, setPlayers] = useState<PlayerRow[]>([]);
  const [visibleCount, setVisibleCount] = useState<number>(GALLERY_PAGE_SIZE);
  const [favorites, setFavorites] = useState<number[]>(() => {
    try {
      return JSON.parse(localStorage.getItem('gch_favorites') || '[]');
    } catch {
      return [];
    }
  });
  const [rarity, setRarity] = useState<string>('all');
  const [showOnlyFavs, setShowOnlyFavs] = useState<boolean>(false);
  const [q, setQ] = useState('');

  useEffect(() => {
    (async () => {
      const pRes = await fetch('/assets/data/players.json?v=20261123');
      if (pRes.ok) setPlayers(await pRes.json());
    })();
  }, []);

  const toggleFav = (id: number) => {
    setFavorites((prev) => {
      const next = prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id];
      localStorage.setItem('gch_favorites', JSON.stringify(next));
      return next;
    });
  };

  const filtered = useMemo(() => {
    let list = [...players];
    if (rarity !== 'all') list = list.filter((p) => p.rarity === rarity);
    if (showOnlyFavs) list = list.filter((p) => favorites.includes(p.id));
    if (q.trim()) {
      const s = q.toLowerCase();
      list = list.filter(
        (p) =>
          p.name.toLowerCase().includes(s) ||
          (p.real_name || '').toLowerCase().includes(s) ||
          p.country.toLowerCase().includes(s),
      );
    }
    return list.sort((a, b) => a.id - b.id);
  }, [players, rarity, showOnlyFavs, favorites, q]);

  // A filter/search change starts a fresh window over the new result set.
  useEffect(() => {
    setVisibleCount(GALLERY_PAGE_SIZE);
  }, [rarity, showOnlyFavs, q, players]);

  // Scroll sentinel: append the next window when the end of the grid is close.
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const el = sentinelRef.current;
    if (!el || visibleCount >= filtered.length) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setVisibleCount((c) => Math.min(c + GALLERY_PAGE_SIZE, filtered.length));
        }
      },
      { rootMargin: '600px 0px' },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [visibleCount, filtered.length]);

  const loadMore = () => {
    setVisibleCount((c) => Math.min(c + GALLERY_PAGE_SIZE, filtered.length));
  };

  return (
    <div style={{ width: '100%', maxWidth: 1400, margin: '0 auto', padding: '0 20px' }}>
      <p style={{ color: '#94a3b8', marginBottom: '1.5rem', fontSize: '0.95rem' }}>
        Galería Genesis Squad — capas: fondo de rareza vertical, jugador transparente, marco y atributos on-chain.
      </p>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, marginBottom: 24, alignItems: 'center' }}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Buscar jugador o país…"
          style={{
            flex: '1 1 250px',
            padding: '10px 14px',
            borderRadius: 8,
            border: '1px solid #334155',
            background: '#0f172a',
            color: '#fff',
            outline: 'none',
            fontSize: '0.9rem'
          }}
        />
        <select
          value={rarity}
          aria-label="Filtrar por rareza"
          onChange={(e) => setRarity(e.target.value)}
          style={{ 
            padding: '10px 14px', 
            borderRadius: 8, 
            background: '#0f172a', 
            color: '#fff', 
            border: '1px solid #334155',
            outline: 'none',
            fontSize: '0.9rem',
            cursor: 'pointer'
          }}
        >
          <option value="all">Todas las rarezas</option>
          <option value="mythic">Mítico</option>
          <option value="legendary">Legendario</option>
          <option value="epic">Épico</option>
          <option value="rare">Raro</option>
          <option value="common">Común</option>
        </select>
        <button
          onClick={() => setShowOnlyFavs(!showOnlyFavs)}
          style={{
            padding: '10px 16px',
            borderRadius: 8,
            background: showOnlyFavs ? '#14f195' : '#0f172a',
            color: showOnlyFavs ? '#000' : '#fff',
            border: showOnlyFavs ? '1px solid #14f195' : '1px solid #334155',
            fontWeight: 700,
            fontSize: '0.9rem',
            cursor: 'pointer',
            transition: 'all 0.3s'
          }}
        >
          ❤️ {showOnlyFavs ? 'Todos' : 'Favoritos'}
        </button>
        <span style={{ alignSelf: 'center', color: '#14f195', fontWeight: 700, marginLeft: 'auto' }}>
          {filtered.length} / 528
        </span>
      </div>
      
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
          gap: '40px 20px',
          justifyContent: 'center',
          padding: '20px 0'
        }}
      >
        {filtered.slice(0, visibleCount).map((p) => (
          <LayeredNftCard 
            key={p.id} 
            player={p} 
            isFav={favorites.includes(p.id)} 
            onToggleFav={toggleFav} 
          />
        ))}
      </div>

      {visibleCount < filtered.length && (
        <div style={{ display: 'flex', justifyContent: 'center', padding: '8px 0 28px' }}>
          <button
            type="button"
            onClick={loadMore}
            style={{
              padding: '12px 28px',
              borderRadius: 10,
              background: 'linear-gradient(135deg, #14f195, #9945ff)',
              color: '#000',
              border: 'none',
              fontWeight: 800,
              fontSize: '0.95rem',
              cursor: 'pointer'
            }}
          >
            {t('collection_load_more')}
          </button>
        </div>
      )}

      {/* Scroll sentinel — grows the window when the grid's end approaches. */}
      <div ref={sentinelRef} aria-hidden="true" style={{ height: 1 }} />
    </div>
  );
};