import React from 'react';
import {AbsoluteFill, Easing, interpolate, staticFile, useCurrentFrame, useVideoConfig, delayRender, continueRender} from 'remotion';

export type Clip = {n: number; label: string; channel: string; date: string; tl_in: number; tl_out: number};
export type Timeline = {
  title: string; subject: string; aspect: string; width: number; height: number; fps: number;
  title_s: number; end_s: number; duration: number; clips: Clip[];
};

// Refs brand v3: graphite, ivory, one ice-cyan accent in small doses. Figtree 600 for type, DM Mono for data.
const GRAPHITE = '#0C0C0D';
const IVORY = '#F2F3F4';
const CYAN = '#86E4F0';
const DIM = 'rgba(242,243,244,0.55)';

const useFonts = () => {
  const [handle] = React.useState(() => delayRender('fonts'));
  React.useEffect(() => {
    const faces = [
      new FontFace('Figtree', `url(${staticFile('Figtree-SemiBold.ttf')})`, {weight: '600'}),
      new FontFace('DM Mono', `url(${staticFile('DMMono-Medium.ttf')})`, {weight: '500'}),
      new FontFace('DM Mono', `url(${staticFile('DMMono-Regular.ttf')})`, {weight: '400'}),
    ];
    Promise.all(faces.map((f) => f.load())).then((l) => { l.forEach((f) => document.fonts.add(f)); continueRender(handle); });
  }, [handle]);
};

const ease = Easing.bezier(0.2, 0.7, 0.1, 1);
const rise = (frame: number, start: number, len = 14) => ({
  opacity: interpolate(frame, [start, start + len], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: ease}),
  transform: `translateY(${interpolate(frame, [start, start + len], [18, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: ease})}px)`,
});

const Grain: React.FC = () => (
  <AbsoluteFill style={{opacity: 0.08, mixBlendMode: 'screen'}}>
    <svg width="100%" height="100%"><filter id="g"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="4" /></filter><rect width="100%" height="100%" filter="url(#g)" /></svg>
  </AbsoluteFill>
);

const TitleCard: React.FC<{t: Timeline; s: number}> = ({t, s}) => {
  const frame = useCurrentFrame();
  const n = t.clips.length;
  const channels = new Set(t.clips.map((c) => c.channel)).size;
  const portrait = t.aspect === '9:16';
  const words = t.title.split(' ');
  return (
    <AbsoluteFill style={{background: GRAPHITE, justifyContent: 'center', padding: `0 ${portrait ? 90 : 160}px`}}>
      <Grain />
      <div style={{fontFamily: 'DM Mono', fontWeight: 500, fontSize: 26 * s, letterSpacing: 6 * s, color: CYAN, textTransform: 'uppercase', ...rise(frame, 2)}}>
        a supercut
      </div>
      <div style={{fontFamily: 'Figtree', fontWeight: 600, fontSize: (portrait ? 150 : 132) * (portrait ? 1 : s), lineHeight: 1.02, color: IVORY, marginTop: 30 * s, letterSpacing: -2 * s}}>
        {words.map((w, i) => (
          <span key={i} style={{display: 'inline-block', marginRight: '0.26em', ...rise(frame, 6 + i * 3)}}>{w}</span>
        ))}
      </div>
      <div style={{fontFamily: 'DM Mono', fontWeight: 400, fontSize: 28 * s, color: DIM, marginTop: 44 * s, ...rise(frame, 6 + words.length * 3 + 6)}}>
        {n} clips · {channels} sources · every clip labelled
      </div>
    </AbsoluteFill>
  );
};

const EndCard: React.FC<{t: Timeline; s: number}> = ({t, s}) => {
  const frame = useCurrentFrame();
  const portrait = t.aspect === '9:16';
  return (
    <AbsoluteFill style={{background: GRAPHITE, justifyContent: 'center', padding: `0 ${portrait ? 90 : 160}px`}}>
      <Grain />
      <div style={{fontFamily: 'DM Mono', fontWeight: 500, fontSize: 24 * s, letterSpacing: 6 * s, color: CYAN, textTransform: 'uppercase', ...rise(frame, 2)}}>sources</div>
      <div style={{marginTop: 34 * s}}>
        {t.clips.slice(0, 8).map((c, i) => (
          <div key={c.n} style={{fontFamily: 'Figtree', fontWeight: 600, fontSize: 40 * s, color: IVORY, marginBottom: 14 * s, ...rise(frame, 6 + i * 3)}}>
            <span style={{fontFamily: 'DM Mono', fontWeight: 400, color: DIM, fontSize: 26 * s, marginRight: 22 * s}}>{String(i + 1).padStart(2, '0')}</span>
            {c.label}
          </div>
        ))}
      </div>
      <div style={{fontFamily: 'DM Mono', fontWeight: 400, fontSize: 22 * s, color: DIM, marginTop: 40 * s, ...rise(frame, 6 + 8 * 3)}}>
        clips belong to their owners · full links in sources.md
      </div>
    </AbsoluteFill>
  );
};

const Label: React.FC<{c: Clip; total: number; s: number; portrait: boolean; frame: number; fps: number; offset: number}> = ({c, total, s, portrait, frame, fps, offset}) => {
  const a = (c.tl_in + offset) * fps;
  const b = (c.tl_out + offset) * fps;
  if (frame < a - 1 || frame > b + 1) return null;
  const op = interpolate(frame, [a + 4, a + 12, b - 10, b - 2], [0, 1, 1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const dx = interpolate(frame, [a + 4, a + 14], [-14, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: ease});
  return (
    <div style={{
      position: 'absolute', left: portrait ? 54 : 72 * s, top: portrait ? 150 : 64 * s,
      opacity: op, transform: `translateX(${dx}px)`, display: 'flex', alignItems: 'center', gap: 16 * s,
      background: 'rgba(12,12,13,0.78)', borderRadius: 999, padding: `${14 * s}px ${28 * s}px`, border: '1px solid rgba(242,243,244,0.14)',
    }}>
      <div style={{width: 12 * s, height: 12 * s, borderRadius: 999, background: CYAN}} />
      <div style={{fontFamily: 'DM Mono', fontWeight: 500, fontSize: 27 * s, color: IVORY, whiteSpace: 'nowrap'}}>{c.label}</div>
      <div style={{fontFamily: 'DM Mono', fontWeight: 400, fontSize: 22 * s, color: DIM, marginLeft: 6 * s}}>{String(c.n + 1).padStart(2, '0')}/{String(total).padStart(2, '0')}</div>
    </div>
  );
};

export const Overlay: React.FC<{timeline: Timeline}> = ({timeline: t}) => {
  useFonts();
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const portrait = t.aspect === '9:16';
  const s = portrait ? 1.0 : t.width / 1920;
  const titleF = Math.round(t.title_s * fps);
  const endStart = Math.round((t.title_s + t.duration) * fps);
  if (frame < titleF) {
    const fade = interpolate(frame, [titleF - 6, titleF - 1], [1, 0], {extrapolateLeft: 'clamp'});
    return <AbsoluteFill style={{opacity: fade}}><TitleCard t={t} s={s} /></AbsoluteFill>;
  }
  if (frame >= endStart) {
    const f = frame - endStart;
    const fade = interpolate(f, [0, 6], [0, 1], {extrapolateRight: 'clamp'});
    return <AbsoluteFill style={{opacity: fade}}><Sequence0 f={f}><EndCard t={t} s={s} /></Sequence0></AbsoluteFill>;
  }
  return (
    <AbsoluteFill>
      {t.clips.map((c) => <Label key={c.n} c={c} total={t.clips.length} s={s} portrait={portrait} frame={frame} fps={fps} offset={t.title_s} />)}
    </AbsoluteFill>
  );
};

// frames inside the end card count from its own start so its animation restarts there
const Sequence0: React.FC<{f: number; children: React.ReactNode}> = ({children}) => <>{children}</>;
