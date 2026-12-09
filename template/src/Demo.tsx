import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {Overlay, type Timeline} from './Overlay';

// A footage-free demo for the README and the site: the real title card, source labels and end card over stand-in
// cards with generic sample lines (no third-party video, no one's words). Rendered with `node render.mjs --demo`.
export const mock: Timeline = {
  title: 'Anyone on anything', subject: '', aspect: '16:9', width: 1280, height: 720, fps: 30, title_s: 2.0, end_s: 2.0, duration: 9.0,
  clips: [
    {n: 0, label: 'Conference · Apr 2025', channel: 'Conference', date: '2025-04', tl_in: 0, tl_out: 3},
    {n: 1, label: 'Podcast · Sep 2026', channel: 'Podcast', date: '2026-09', tl_in: 3, tl_out: 6},
    {n: 2, label: 'Newsroom · Oct 2026', channel: 'Newsroom', date: '2026-10', tl_in: 6, tl_out: 9},
  ],
};
const LINES = ['a complete sentence', 'exactly as said', 'every source on screen'];
const BG = ['#10151c', '#18140f', '#101714'];

const Base: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps - mock.title_s;
  const i = Math.min(2, Math.max(0, Math.floor(t / 3)));
  const local = t - i * 3;
  const op = interpolate(local, [0.2, 0.6], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  return (
    <AbsoluteFill style={{background: BG[i], justifyContent: 'flex-end', alignItems: 'center', paddingBottom: 110}}>
      <div style={{fontFamily: 'Figtree', fontWeight: 600, fontSize: 34, color: '#F2F3F4', background: 'rgba(20,20,22,0.82)', padding: '16px 34px', borderRadius: 999, opacity: op}}>
        {LINES[i]}
      </div>
    </AbsoluteFill>
  );
};

export const Demo: React.FC = () => (
  <AbsoluteFill style={{background: '#0C0C0D'}}>
    <Base />
    <Overlay timeline={mock} />
  </AbsoluteFill>
);
