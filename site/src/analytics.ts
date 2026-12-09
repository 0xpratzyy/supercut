// PostHog for supercut.refs.video, in the same project as refs.video (676157). Every event carries `site: "supercut"`.
type PH = {capture: (event: string, props?: Record<string, unknown>) => unknown};

const KEY = 'phc_umZB9mrvzN4TiBNwwHPEhNHy9mZRooRbEDbFowx8e3JY'; // public project token
type Props = Record<string, unknown>;

let ph: PH | null = null;
const queue: [string, Props | undefined][] = [];

export function track(event: string, props?: Props) {
  if (ph) ph.capture(event, props);
  else if (queue.length < 50) queue.push([event, props]);
}

export function initAnalytics() {
  if (location.hostname !== 'supercut.refs.video') return;
  const start = () =>
    import('posthog-js').then(({default: posthog}) => {
      posthog.init(KEY, {
        api_host: '/ingest',
        ui_host: 'https://us.posthog.com',
        persistence: 'localStorage+cookie',
        cross_subdomain_cookie: true,
        capture_pageview: false,
        capture_pageleave: true,
        autocapture: true,
        disable_session_recording: true,
        loaded: (p) => {
          p.register({site: 'supercut'});
          p.capture('$pageview');
          ph = p;
          for (const [e, pr] of queue.splice(0)) p.capture(e, pr);
        },
      });
    }).catch(() => {});
  const idle = () => ('requestIdleCallback' in window ? requestIdleCallback(() => start(), {timeout: 3000}) : setTimeout(start, 1500));
  if (document.readyState === 'complete') idle();
  else addEventListener('load', idle, {once: true});
}

export function refsUrl(path = '/', tag?: string) {
  if (path.startsWith('/archive')) return `https://refs.video/archive${tag ? `?tag=${tag}` : ''}`;
  return `https://refs.video${path}?from=supercut&utm_source=supercut&utm_medium=page&utm_campaign=launch`;
}
export type CtaWhere = 'install' | 'after_try' | 'header' | 'footer' | 'upsell';
export const ctaClick = (where: CtaWhere, style?: string, extra?: Props) => track('supercut_refs_cta_clicked', {where, ...(style ? {style} : {}), ...extra});

export function trackScrollDepth() {
  const sent = new Set<number>();
  const on = () => {
    const h = document.documentElement;
    const pct = ((h.scrollTop + innerHeight) / Math.max(1, h.scrollHeight)) * 100;
    for (const d of [25, 50, 75, 100]) if (pct >= d - 0.5 && !sent.has(d)) { sent.add(d); track('supercut_scrolled', {depth: d}); }
    if (sent.size === 4) removeEventListener('scroll', on);
  };
  addEventListener('scroll', on, {passive: true});
}

// Each named section once, when 40% of it is on screen.
export function trackSectionViews(ids: string[]) {
  if (!('IntersectionObserver' in window)) return;
  const seen = new Set<string>();
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      const id = (e.target as HTMLElement).dataset.track || e.target.id;
      if (e.isIntersecting && !seen.has(id)) { seen.add(id); track('supercut_section_viewed', {section: id}); io.unobserve(e.target); }
    }
  }, {threshold: 0.4});
  for (const id of ids) { const el = document.getElementById(id) || document.querySelector(`[data-track="${id}"]`); if (el) io.observe(el); }
}

// Engaged time: 10 / 30 / 60 / 120 s with the tab visible.
export function trackEngagement() {
  const marks = [10, 30, 60, 120];
  let visible = 0, last = Date.now();
  const tick = () => {
    const now = Date.now();
    if (document.visibilityState === 'visible') visible += (now - last) / 1000;
    last = now;
    while (marks.length && visible >= marks[0]) track('supercut_engaged', {seconds: marks.shift()});
    if (!marks.length) clearInterval(id);
  };
  const id = setInterval(tick, 1000);
  document.addEventListener('visibilitychange', () => { last = Date.now(); });
}
