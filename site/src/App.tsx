import {useEffect, useRef, useState} from 'react';
import {ctaClick, refsUrl, track, trackEngagement, trackScrollDepth, trackSectionViews} from './analytics';

const REPO_URL = 'https://github.com/0xpratzyy/supercut';

type ReelId = 'facerush' | 'circle' | 'cinema' | 'pioneers' | 'launch' | 'clips';
type VisualReelId = Exclude<ReelId, 'clips' | 'facerush'>;
type ViewMode = 'video' | 'sheet';
type AgentId = 'claude' | 'codex';
type Aspect = '16:9' | '9:16' | '1:1';
type HighlightMode = 'box' | 'outline' | 'marker' | 'none';
type SignWord = 'CINEMA' | 'CAFE' | 'STOP';
type StripFilter = 'all' | 'reel' | 'proof';

interface ShotMeta {
  label: string;
  detail: string;
}

const CIRCLE_SHOTS: ShotMeta[] = [
  {label: '01 / 12 · Coffee cup', detail: 'from above · clip, tracked'},
  {label: '02 / 12 · Brown eye', detail: 'iris · clip, tracked'},
  {label: '03 / 12 · Full moon', detail: 'through haze · clip, tracked'},
  {label: '04 / 12 · Clay on the wheel', detail: 'pottery · clip, tracked'},
  {label: '05 / 12 · Speedometer', detail: 'dashboard · clip, tracked'},
  {label: '06 / 12 · Blue eye', detail: 'iris · clip, tracked'},
  {label: '07 / 12 · Clock', detail: 'on black · clip, tracked'},
  {label: '08 / 12 · Lens aperture', detail: 'Hasselblad · clip, tracked'},
  {label: '09 / 12 · Amber eye', detail: 'iris · clip, tracked'},
  {label: '10 / 12 · Earth', detail: 'NASA DSCOVR · clip, tracked'},
  {label: '11 / 12 · Eye close-up', detail: 'iris · clip, tracked'},
  {label: '12 / 12 · Sun', detail: 'NASA SDO · clip, tracked'},
];

const SIGN_SETS: Record<SignWord, {guide: string; guideW: number; guideH: number; shots: ShotMeta[]}> = {
  CINEMA: {
    guide: '/demo/cinema-guides.jpg',
    guideW: 1008,
    guideH: 588,
    shots: [
      {label: '01 / 09 · Guild Cinema', detail: 'Albuquerque · neon'},
      {label: '02 / 09 · Cinéma Accattone', detail: 'Paris · storefront'},
      {label: '03 / 09 · Le Normandy 1929', detail: 'France · Art Deco'},
      {label: '04 / 09 · UA Cinema', detail: 'Blue neon marquee'},
      {label: '05 / 09 · Island Cinema', detail: 'Georgia · carved sign'},
      {label: '06 / 09 · Oak Street', detail: 'Minneapolis · marquee'},
      {label: '07 / 09 · Cinéma Club', detail: 'Paris · etched glass'},
      {label: '08 / 09 · Stone Arch', detail: 'Minneapolis · filmstrip'},
      {label: '09 / 09 · Cinema Village', detail: 'New York · script neon'},
    ],
  },
  CAFE: {
    guide: '/demo/cafe-guides.jpg',
    guideW: 1008,
    guideH: 588,
    shots: [
      {label: '01 / 07 · Alexandria Cafe', detail: 'Tennessee · red/blue neon'},
      {label: '02 / 07 · Internet Cafe 24h', detail: 'Green/red neon script'},
      {label: '03 / 07 · Magnolia Cafe', detail: 'Austin · vintage marquee'},
      {label: '04 / 07 · Roy’s Motel & Cafe', detail: 'Route 66 · Amboy, CA'},
      {label: '05 / 07 · Café du Commerce', detail: 'Belley, France · awning'},
      {label: '06 / 07 · Golden Burro Cafe', detail: 'Leadville · blue neon'},
      {label: '07 / 07 · Dwyer’s Cafe', detail: 'Lafayette · neon sign'},
    ],
  },
  STOP: {
    guide: '/demo/stop-guides.jpg',
    guideW: 1008,
    guideH: 588,
    shots: [
      {label: '01 / 09 · Betws-y-Coed', detail: 'Wales · stone wall'},
      {label: '02 / 09 · Ffriddoedd Rd', detail: 'Bangor · blue sky'},
      {label: '03 / 09 · Ffordd y Gogledd', detail: 'Caernarfon · coastal'},
      {label: '04 / 09 · Snowdon St', detail: 'Y Felinheli · red octagon'},
      {label: '05 / 09 · Bethesda Rd', detail: 'Woodland verge'},
      {label: '06 / 09 · Hedgerow Junction', detail: 'Bethesda · foliage'},
      {label: '07 / 09 · Overcast Junction', detail: 'Y Felinheli · painted'},
      {label: '08 / 09 · Gloss Red Octagon', detail: 'Bethesda · road sign'},
      {label: '09 / 09 · Bangor Brickwork', detail: 'Urban junction'},
    ],
  },
};

const EYE_SHOTS: ShotMeta[] = [
  {label: '01 / 09 · Ada Lovelace', detail: '1840 · 0.0° pupil lock'},
  {label: '02 / 09 · Nikola Tesla', detail: '1890 · 0.0° pupil lock'},
  {label: '03 / 09 · Marie Curie', detail: '1920s · 0.0° pupil lock'},
  {label: '04 / 09 · Alan Turing', detail: '1928 · 0.0° pupil lock'},
  {label: '05 / 09 · Albert Einstein', detail: '1947 · 0.0° pupil lock'},
  {label: '06 / 09 · Grace Hopper', detail: '1984 · 0.0° pupil lock'},
  {label: '07 / 09 · Katherine Johnson', detail: '1983 · 0.0° pupil lock'},
  {label: '08 / 09 · Margaret Hamilton', detail: '1995 · 0.0° pupil lock'},
  {label: '09 / 09 · Steve Jobs', detail: '2010 · 0.0° pupil lock'},
];

const LAUNCH_SHOTS: ShotMeta[] = [
  {label: '“What” · fastcompany.com', detail: '0.19 px drift'},
  {label: '“we” · creativebloq.com', detail: '0.19 px drift'},
  {label: '“build” · smashingmagazine.com', detail: '0.06 px drift'},
  {label: '“today” · lithub.com', detail: '0.05 px drift'},
  {label: '“shapes” · nature.com', detail: '0.00 px drift'},
  {label: '“the” · theverge.com', detail: '0.19 px drift'},
  {label: '“future” · joshwcomeau.com', detail: '0.43 px drift'},
];

interface NasaClip {
  n: number;
  t: number;
  end: number;
  label: string;
  year: string;
  lufs: string;
  quote: string;
}

const NASA_CLIPS: NasaClip[] = [
  {n: 0, t: 0.0, end: 8.01, label: 'Apollo to Artemis', year: '2022', lufs: '-16.1 LUFS', quote: 'We choose to go to the moon in this decade and do the other things not because they are easy, but because they are hard.'},
  {n: 1, t: 8.01, end: 11.9, label: 'We Are Focused', year: '2021', lufs: '-16.1 LUFS', quote: 'Our destiny is always to go and see what’s further and what’s next.'},
  {n: 2, t: 11.9, end: 16.52, label: 'We Are Going', year: '2019', lufs: '-16.0 LUFS', quote: 'The trail we blazed cut through the fictions of science, and showed us all what was possible.'},
  {n: 3, t: 16.52, end: 21.52, label: 'Artemis II', year: '2026', lufs: '-16.0 LUFS', quote: 'Pushing ourselves to explore is just core to who we are. It’s a part of being a human.'},
  {n: 4, t: 21.52, end: 24.55, label: 'Onward to Moon', year: '2024', lufs: '-15.8 LUFS', quote: 'The Artemis generation stands ready.'},
];

const RUSH_SHOTS: ShotMeta[] = [{label: '42 addresses', detail: '2009–2017 · eyes locked'}];

interface ReelMeta {
  id: ReelId;
  num: string;
  word: string;
  name: string;
  tags: {label: string; ice?: boolean}[];
  desc: string;
  subcmd: string;
}

const REEL_ORDER: ReelId[] = ['facerush', 'circle', 'cinema', 'pioneers', 'launch', 'clips'];

const REELS: Record<ReelId, ReelMeta> = {
  facerush: {
    id: 'facerush',
    num: '01',
    word: 'FACES.',
    name: 'Face rush',
    tags: [{label: 'VIDEO CLIPS'}, {label: 'EYE LOCK', ice: true}],
    desc: 'One face across eight years: 42 White House weekly addresses, 2009 to 2017. Supercut tracks the eyes frame by frame, pins them to one spot and cuts every 2–6 frames. Footage: public domain, Wikimedia Commons.',
    subcmd: 'images --anchor face --rush',
  },
  circle: {
    id: 'circle',
    num: '02',
    word: 'CIRCLES.',
    name: 'Circle lock',
    tags: [{label: 'VIDEO CLIPS'}, {label: 'CIRCLE TRACKING', ice: true}],
    desc: 'Real moving footage, found by the skill: a cup from above, an eye, the Moon, clay on the wheel, a speedometer. Every circle is tracked frame by frame and held to the same centre and size.',
    subcmd: 'images --anchor circle',
  },
  cinema: {
    id: 'cinema',
    num: '03',
    word: 'SIGNS.',
    name: 'Sign lock',
    tags: [{label: 'IMAGES'}, {label: 'APPLE VISION OCR', ice: true}],
    desc: 'Real photographed street signs and neon marquees held dead centre. Zero fake text pasted on top.',
    subcmd: 'images make-sign',
  },
  pioneers: {
    id: 'pioneers',
    num: '04',
    word: 'EYES.',
    name: 'Eye lock',
    tags: [{label: 'IMAGES'}, {label: '0° EYE LINE', ice: true}],
    desc: 'Nine portraits rotated and scaled to 0.0° eye alignment with automatic edge fill.',
    subcmd: 'images --anchor face',
  },
  launch: {
    id: 'launch',
    num: '05',
    word: 'INK.',
    name: 'Ink lock',
    tags: [{label: 'PAGES'}, {label: '0.43 PX MAX', ice: true}],
    desc: 'One sentence cut word by word across seven live websites, aligned to the pixel.',
    subcmd: 'pages make',
  },
  clips: {
    id: 'clips',
    num: '06',
    word: 'SPEECH.',
    name: 'Clips',
    tags: [{label: 'CLIPS'}, {label: '−16 LUFS', ice: true}],
    desc: 'Five public-domain NASA films cut on silence, every spoken statement kept whole.',
    subcmd: 'clips assemble',
  },
};

interface StripItem {
  id: string;
  reel: ReelId;
  view: ViewMode;
  kind: 'Reel' | 'Proof';
  title: string;
  meta: string;
  thumb: string;
  video?: string;
}

const STRIP_ITEMS: StripItem[] = [
  {id: 'facerush-reel', reel: 'facerush', view: 'video', kind: 'Reel', title: 'Face rush', meta: '42 ADDRESSES · 2009–2017', thumb: '/demo/facerush-poster.jpg', video: '/demo/facerush-8years.mp4'},
  {id: 'facerush-proof', reel: 'facerush', view: 'sheet', kind: 'Proof', title: 'Face rush · Proof sheet', meta: '42 FACES · EYE LOCK', thumb: '/demo/facerush-guides.jpg'},
  {id: 'circle-reel', reel: 'circle', view: 'video', kind: 'Reel', title: 'Circle lock', meta: '120 BPM · TRACKED CLIPS', thumb: '/demo/circle-poster.jpg', video: '/demo/circle-lock.mp4'},
  {id: 'circle-proof', reel: 'circle', view: 'sheet', kind: 'Proof', title: 'Circle lock · Proof sheet', meta: '12 CLIPS · CONCENTRIC', thumb: '/demo/circle-guides.jpg'},
  {id: 'cinema-reel', reel: 'cinema', view: 'video', kind: 'Reel', title: 'Sign lock', meta: '165 BPM · APPLE VISION OCR', thumb: '/demo/cinema-poster.jpg', video: '/demo/cinema-ocr.mp4'},
  {id: 'cinema-proof', reel: 'cinema', view: 'sheet', kind: 'Proof', title: 'Sign lock · Proof sheet', meta: 'CINEMA · CAFE · STOP SIGNS', thumb: '/demo/cinema-guides.jpg'},
  {id: 'pioneers-reel', reel: 'pioneers', view: 'video', kind: 'Reel', title: 'Eye lock', meta: '136 BPM · 0° HORIZON', thumb: '/demo/pioneers-poster.jpg', video: '/demo/pioneers-eyelock.mp4'},
  {id: 'pioneers-proof', reel: 'pioneers', view: 'sheet', kind: 'Proof', title: 'Eye lock · Proof sheet', meta: '9 PORTRAITS · PUPIL LOCK', thumb: '/demo/pioneers-guides.jpg'},
  {id: 'launch-reel', reel: 'launch', view: 'video', kind: 'Reel', title: 'Ink lock', meta: '132 BPM · 0.43 PX MAX', thumb: '/demo/launch-poster.jpg', video: '/demo/launch-cut.mp4'},
  {id: 'launch-proof', reel: 'launch', view: 'sheet', kind: 'Proof', title: 'Ink lock · Proof sheet', meta: '7 WEBSITES · CAP & BASELINE', thumb: '/demo/launch-contact.jpg'},
  {id: 'clips-reel', reel: 'clips', view: 'video', kind: 'Reel', title: 'Clips', meta: '−16 LUFS · 5 NASA FILMS', thumb: '/demo/clips-poster.jpg', video: '/demo/clips-demo.mp4'},
];

const REFS_FILMS = [
  {ref: 'REF-3252', id: '1981371951894667279', by: 'LTX Studio', thumb: 'https://pbs.twimg.com/amplify_video_thumb/1981371797661765633/img/bhlpvR6Sm3_-YnsN.jpg?name=small', shots: 25, cpm: 30.6, bpm: 144},
  {ref: 'REF-4798', id: '1782782211399279076', by: 'Perplexity', thumb: 'https://pbs.twimg.com/ext_tw_video_thumb/1782779590324162560/pu/img/33yZVuc2SN61r523.jpg?name=small', shots: 35, cpm: 29.6, bpm: 145},
  {ref: 'REF-1835', id: 'yt-If-SN1yG2kE', by: 'BMW', thumb: 'https://i.ytimg.com/vi/If-SN1yG2kE/mqdefault.jpg', shots: 43, cpm: 33.6, bpm: null},
  {ref: 'REF-3204', id: '1894447062206615868', by: 'Factory', thumb: 'https://pbs.twimg.com/ext_tw_video_thumb/1894438362091581440/pu/img/MxsWlTVSLIeDM0Oi.jpg?name=small', shots: 13, cpm: 12.5, bpm: 123},
  {ref: 'REF-3828', id: '1840757312912564366', by: 'Wispr Flow', thumb: 'https://pbs.twimg.com/ext_tw_video_thumb/1840737594386391040/pu/img/HGeYQSicgtTWSw3A.jpg?name=small', shots: 17, cpm: 10.4, bpm: 94},
  {ref: 'REF-3758', id: '2082876358397477109', by: 'Hebbia', thumb: 'https://pbs.twimg.com/media/HOfcte6WQAAhj7I.jpg?name=small', shots: 3, cpm: 3.3, bpm: 112},
  {ref: 'REF-5304', id: '2115050943557537966', by: 'Bitget Wallet', thumb: 'https://pbs.twimg.com/amplify_video_thumb/2115041643409887232/img/xc1UL-OCPctZsEY5.jpg?name=small', shots: 19, cpm: 22.0, bpm: 92},
  {ref: 'REF-3418', id: '1952732150928724043', by: 'Google DeepMind', thumb: 'https://pbs.twimg.com/media/Gxl_qUNX0AE0d1N.jpg?name=small', shots: 25, cpm: 10.1, bpm: null},
  {ref: 'REF-4968', id: '1994353194420547837', by: 'Kimi', thumb: 'https://pbs.twimg.com/amplify_video_thumb/1994343511559409664/img/iOCSG4f-Q2Gi7PfD.jpg?name=small', shots: 9, cpm: 12.0, bpm: 84},
  {ref: 'REF-4806', id: '1797976337849995414', by: 'Captions', thumb: 'https://pbs.twimg.com/ext_tw_video_thumb/1797974373745278976/pu/img/pmfuO4kgrhQquoCn.jpg?name=small', shots: 19, cpm: 32.2, bpm: 129},
  {ref: 'REF-5386', id: '2105341653468774723', by: 'Reflect', thumb: 'https://pbs.twimg.com/amplify_video_thumb/2104982548606562304/img/IJq32DJsLsNSDDvY.jpg?name=small', shots: 1, cpm: 0, bpm: 100},
  {ref: 'REF-5796', id: '2045655599468134649', by: 'Creator', thumb: 'https://pbs.twimg.com/amplify_video_thumb/2045653532036968448/img/yN5IDLgEuR1lb-_j.jpg?name=small', shots: 9, cpm: 5.3, bpm: 110},
];

const INSTALL_CMDS: Record<AgentId, string> = {
  claude: `git clone ${REPO_URL} ~/.claude/skills/supercut`,
  codex: `git clone ${REPO_URL} ~/.agents/skills/supercut`,
};

interface EngineState {
  bpm: Record<'circle' | 'cinema' | 'pioneers' | 'launch', number>;
  aspect: Record<ReelId, Aspect>;
  circleAnchor: 'circle' | 'center';
  eyeAnchor: 'face' | 'center';
  signWord: SignWord;
  highlight: HighlightMode;
  push: Record<'circle' | 'cinema' | 'pioneers' | 'launch', 0 | 8 | 16>;
  flash: Record<'circle' | 'cinema' | 'pioneers' | 'launch', boolean>;
  guides: Record<'circle' | 'cinema' | 'pioneers' | 'launch', boolean>;
  clipSpeed: 0.85 | 1 | 1.15;
  loopClip: boolean;
  enabledClips: boolean[];
}

const INITIAL_ENGINE: EngineState = {
  bpm: {circle: 120, cinema: 165, pioneers: 136, launch: 132},
  aspect: {facerush: '16:9', circle: '16:9', cinema: '16:9', pioneers: '16:9', launch: '16:9', clips: '16:9'},
  circleAnchor: 'circle',
  eyeAnchor: 'face',
  signWord: 'CINEMA',
  highlight: 'box',
  push: {circle: 8, cinema: 8, pioneers: 8, launch: 8},
  flash: {circle: true, cinema: true, pioneers: true, launch: false},
  guides: {circle: false, cinema: false, pioneers: false, launch: false},
  clipSpeed: 1,
  loopClip: false,
  enabledClips: [true, true, true, true, true],
};

function frameFolderFor(reel: VisualReelId, st: EngineState): string {
  if (reel === 'circle') return st.circleAnchor === 'circle' ? 'circle' : 'circle-center';
  if (reel === 'cinema') return `sign-${st.signWord.toLowerCase()}`;
  if (reel === 'pioneers') return st.eyeAnchor === 'face' ? 'eye-face' : 'eye-center';
  return `ink-${st.highlight}`;
}

function shotsFor(reel: ReelId, st: EngineState): ShotMeta[] {
  if (reel === 'facerush') return RUSH_SHOTS;
  if (reel === 'circle') return CIRCLE_SHOTS;
  if (reel === 'cinema') return SIGN_SETS[st.signWord].shots;
  if (reel === 'pioneers') return EYE_SHOTS;
  if (reel === 'launch') return LAUNCH_SHOTS;
  return NASA_CLIPS.map((c) => ({label: `0${c.n + 1} / 05 · ${c.label}`, detail: `${c.year} · ${c.lufs}`}));
}

function proofFor(reel: ReelId, st: EngineState): {src: string; w: number; h: number} | null {
  if (reel === 'facerush') return {src: '/demo/facerush-guides.jpg', w: 1600, h: 676};
  if (reel === 'circle') return {src: '/demo/circle-guides.jpg', w: 676, h: 396};
  if (reel === 'cinema') {
    const s = SIGN_SETS[st.signWord];
    return {src: s.guide, w: s.guideW, h: s.guideH};
  }
  if (reel === 'pioneers') return {src: '/demo/pioneers-guides.jpg', w: 1008, h: 588};
  if (reel === 'launch') return {src: '/demo/launch-contact.jpg', w: 1472, h: 974};
  return null;
}

function buildCli(reel: ReelId, st: EngineState): string {
  const asp = st.aspect[reel];
  if (reel === 'facerush') {
    return `python3 scripts/supercut.py images --manifest manifest.json --work work/rush --out face-rush.mp4 --anchor face --rush --rush-open 2.7 --no-labels --aspect ${asp} --end-card "8 YEARS"`;
  }
  if (reel === 'circle') {
    return `python3 scripts/supercut.py images find-circles --work work/find "coffee cup top view" "eye close up" "full moon" "pottery wheel" "speedometer" "wall clock" && python3 scripts/supercut.py images --manifest work/find/manifest.json --work work/circles --out circles.mp4 --anchor ${st.circleAnchor} --aspect ${asp} --bpm ${st.bpm.circle} --push ${(st.push.circle / 100).toFixed(2)} --ramp${st.flash.circle ? ' --flash' : ''}`;
  }
  if (reel === 'cinema') {
    return `python3 scripts/supercut.py images make-sign "${st.signWord}" --work work/${st.signWord.toLowerCase()} --out ${st.signWord.toLowerCase()}.mp4 --aspect ${asp} --bpm ${st.bpm.cinema} --push ${(st.push.cinema / 100).toFixed(2)}${st.flash.cinema ? ' --flash' : ''}`;
  }
  if (reel === 'pioneers') {
    return `python3 scripts/supercut.py images ./pioneers/ --work work/eyes --out eyes.mp4 --anchor ${st.eyeAnchor} --aspect ${asp} --bpm ${st.bpm.pioneers} --push ${(st.push.pioneers / 100).toFixed(2)}${st.flash.pioneers ? ' --flash' : ''}`;
  }
  if (reel === 'launch') {
    return `python3 scripts/supercut.py pages make "What we build today shapes the future" --work work/cut --out cut.mp4 --aspect ${asp} --bpm ${st.bpm.launch} --highlight ${st.highlight} --push ${(st.push.launch / 100).toFixed(2)}`;
  }
  const activeLabels = NASA_CLIPS.filter((_, i) => st.enabledClips[i]).map((c) => c.label).join(', ');
  return `python3 scripts/supercut.py clips search --work work/nasa --subject "NASA" "Artemis" && python3 scripts/supercut.py clips assemble --work work/nasa --aspect ${asp} && python3 scripts/supercut.py clips render --work work/nasa --style glass # ${activeLabels}`;
}

function buildPrompt(reel: ReelId, st: EngineState, view: ViewMode): string {
  const asp = st.aspect[reel];
  if (reel === 'facerush') {
    return `Use the supercut skill. Find 42 public-domain weekly addresses of one speaker across eight years, lock the eyes in one spot with --anchor face, and rush-cut every 2–6 frames, ending on an "8 YEARS" end card. ${asp}. ${view === 'sheet' ? 'Show me contact_guides.jpg first and wait for approval before final render, ' : 'Show me the contact sheet before the final render, '}then export MP4, Premiere/Resolve XML, and sources.md.`;
  }
  const proofNote = view === 'sheet'
    ? 'Show me contact_guides.jpg first and wait for approval before final render, '
    : 'Show me the contact sheet before the final render, ';

  if (reel === 'circle') {
    return `Use the supercut skill. Make a ${st.circleAnchor === 'circle' ? 'circle-locked' : 'center-cut'} match cut of round things: find real clips of cups, eyes, the Moon, pottery wheels, clocks and dials across different worlds, lock them with --anchor ${st.circleAnchor}, tracking the circle through every frame, and cut faster and faster on the beat. ${asp}, ${st.bpm.circle} BPM, ${st.push.circle}% push-in${st.flash.circle ? ', flash on cut' : ''}. ${proofNote}then export MP4, Premiere/Resolve XML with beat markers, and sources.md.`;
  }
  if (reel === 'cinema') {
    return `Use the supercut skill. Find real photographed "${st.signWord}" signs via Apple Vision OCR (zero text overlays). ${asp}, ${st.bpm.cinema} BPM, ${st.push.cinema}% push-in${st.flash.cinema ? ', flash on cut' : ''}. ${proofNote}then export MP4, Premiere/Resolve XML with beat markers, and sources.md.`;
  }
  if (reel === 'pioneers') {
    return `Use the supercut skill. Cut the portraits in ./pioneers/ with --anchor ${st.eyeAnchor}. ${asp}, ${st.bpm.pioneers} BPM, ${st.push.pioneers}% push-in${st.flash.pioneers ? ', flash on cut' : ''}. ${proofNote}then export MP4, Premiere/Resolve XML with beat markers, and sources.md.`;
  }
  if (reel === 'launch') {
    return `Use the supercut skill. Make a webpage match cut of "What we build today shapes the future" with --highlight ${st.highlight}. ${asp}, ${st.bpm.launch} BPM, ${st.push.launch}% push-in. ${proofNote}then export MP4, Premiere/Resolve XML with beat markers, and sources.md.`;
  }
  const count = st.enabledClips.filter(Boolean).length;
  return `Use the supercut skill. Cut ${count} complete NASA statements normalized to -16 LUFS at ${st.clipSpeed}x pacing, ${asp}, glass bottom captions, and export MP4, Premiere/Resolve XML, and sources.md.`;
}

const IcoCopy = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="9" y="9" width="13" height="13" rx="2" />
    <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
  </svg>
);

const IcoCheck = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <polyline points="20 6 9 17 4 12" />
  </svg>
);

const IcoGitHub = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M12 .3a12 12 0 0 0-3.8 23.4c.6.1.8-.3.8-.6v-2c-3.3.7-4-1.6-4-1.6-.6-1.4-1.4-1.8-1.4-1.8-1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.7-1.6-2.7-.3-5.5-1.3-5.5-5.9 0-1.3.5-2.4 1.2-3.2 0-.4-.5-1.6.2-3.2 0 0 1-.3 3.3 1.2a11.5 11.5 0 0 1 6 0C17.3 4.7 18.3 5 18.3 5c.7 1.6.2 2.9.1 3.2.8.8 1.2 1.9 1.2 3.2 0 4.6-2.8 5.6-5.5 5.9.5.4.9 1.1.9 2.2v3.3c0 .3.2.7.8.6A12 12 0 0 0 12 .3" />
  </svg>
);

const IcoSliders = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" aria-hidden="true">
    <line x1="4" y1="7" x2="20" y2="7" /><circle cx="9" cy="7" r="2.2" fill="var(--bg)" />
    <line x1="4" y1="17" x2="20" y2="17" /><circle cx="15" cy="17" r="2.2" fill="var(--bg)" />
  </svg>
);

function RefsMarqueeRow({films, reverse = false}: {films: typeof REFS_FILMS; reverse?: boolean}) {
  const doubled = [...films, ...films];
  return (
    <div className={`reel-row${reverse ? ' rev' : ''}`}>
      <ul className="reel-track" role="list">
        {doubled.map((f, i) => (
          <li key={`${f.ref}-${i}`} aria-hidden={i >= films.length || undefined}>
            <a
              href={`https://refs.video/v/${f.id}?from=supercut&utm_source=supercut&utm_medium=page&utm_campaign=launch`}
              target="_blank"
              rel="noopener"
              tabIndex={i >= films.length ? -1 : undefined}
              onClick={() => ctaClick('upsell', 'reference_film', {ref: f.ref, by: f.by})}
            >
              <img src={f.thumb} alt={i < films.length ? `${f.by} reference frame` : ''} decoding="async" />
              <span className="reel-ref">{f.ref}</span>
              <div className="reel-meta">
                <b>{f.by}</b>
                <span>{f.shots} shots · {f.cpm.toFixed(1)} cuts/min{f.bpm ? ` · ${f.bpm} BPM` : ''}</span>
              </div>
              <div className="reel-cuts" aria-hidden="true">
                {Array.from({length: 12}).map((_, k) => <i key={k} />)}
              </div>
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TimelineFooter() {
  const rootRef = useRef<HTMLElement>(null);
  const DURATION = 44;
  const DEFAULT_T = 12.5;

  const fmt = (sec: number) => {
    const r = Math.max(0, Math.round(sec));
    const m = Math.floor((r % 3600) / 60);
    const s = r % 60;
    return `${m < 10 ? '0' : ''}${m}:${s < 10 ? '0' : ''}${s}`;
  };

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const lanes = root.querySelector<HTMLElement>('.lf-lanes');
    const ph = root.querySelector<HTMLElement>('.lf-ph');
    const tc = root.querySelector<HTMLElement>('.lf-tc');
    const ruler = root.querySelector<HTMLElement>('[data-ruler]');
    if (!lanes || !ph || !tc || !ruler) return;

    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const st = {t: DEFAULT_T, hold: false, drag: false, visible: true, raf: 0, last: performance.now(), w: lanes.clientWidth || 1, sec: -1, left: false};
    const clips = [...lanes.querySelectorAll<HTMLElement>('[data-clip]')].map((el) => ({
      el,
      a: Number(el.dataset.a),
      b: Number(el.dataset.b),
      on: false,
    }));

    const paint = () => {
      const x = (st.t / DURATION) * st.w;
      ph.style.transform = `translate3d(${x.toFixed(1)}px,0,0)`;
      const s = Math.floor(st.t);
      if (s !== st.sec) {
        st.sec = s;
        tc.textContent = fmt(s);
      }
      const isLeft = x > st.w - 42;
      if (isLeft !== st.left) {
        st.left = isLeft;
        tc.dataset.side = isLeft ? 'left' : 'right';
      }
      for (const c of clips) {
        const live = st.t >= c.a && st.t < c.b;
        if (live !== c.on) {
          c.on = live;
          c.el.setAttribute('data-live', live ? 'true' : 'false');
        }
      }
    };

    const tick = (now: number) => {
      st.raf = 0;
      if (!st.hold) st.t = (st.t + Math.min(0.1, (now - st.last) / 1000) * 0.2) % DURATION;
      st.last = now;
      paint();
      if (st.visible && !st.hold) st.raf = requestAnimationFrame(tick);
    };

    const start = () => {
      if (!reduce && !st.raf && st.visible && !st.hold) {
        st.last = performance.now();
        st.raf = requestAnimationFrame(tick);
      }
    };
    const stop = () => {
      if (st.raf) cancelAnimationFrame(st.raf);
      st.raf = 0;
    };

    const scrub = (clientX: number) => {
      const rect = lanes.getBoundingClientRect();
      st.t = Math.min(DURATION - 0.01, Math.max(0, ((clientX - rect.left) / Math.max(1, rect.width)) * DURATION));
      paint();
    };

    const ro = new ResizeObserver(() => {
      st.w = lanes.clientWidth || 1;
      paint();
    });
    ro.observe(lanes);

    const io = new IntersectionObserver((entries) => {
      st.visible = entries[0]?.isIntersecting ?? true;
      if (st.visible) start();
      else stop();
    }, {threshold: 0.05});
    io.observe(root);

    const onEnter = () => { st.hold = true; stop(); };
    const onMove = (e: PointerEvent) => { if (st.hold || st.drag) scrub(e.clientX); };
    const onLeave = () => {
      if (!st.drag) {
        st.hold = false;
        st.t = DEFAULT_T;
        paint();
        start();
      }
    };
    const onDown = (e: PointerEvent) => {
      st.drag = true;
      st.hold = true;
      stop();
      ruler.setPointerCapture(e.pointerId);
      scrub(e.clientX);
    };
    const onUp = (e: PointerEvent) => {
      if (!st.drag) return;
      st.drag = false;
      try { ruler.releasePointerCapture(e.pointerId); } catch { /* ignore */ }
      st.hold = false;
      start();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
        e.preventDefault();
        st.hold = true;
        stop();
        st.t = Math.min(DURATION - 0.01, Math.max(0, st.t + (e.key === 'ArrowRight' ? 1 : -1)));
        paint();
      }
    };

    paint();
    start();
    lanes.addEventListener('pointerenter', onEnter);
    lanes.addEventListener('pointermove', onMove);
    lanes.addEventListener('pointerleave', onLeave);
    ruler.addEventListener('pointerdown', onDown);
    ruler.addEventListener('pointerup', onUp);
    ruler.addEventListener('pointercancel', onUp);
    ruler.addEventListener('keydown', onKey);

    return () => {
      stop();
      ro.disconnect();
      io.disconnect();
      lanes.removeEventListener('pointerenter', onEnter);
      lanes.removeEventListener('pointermove', onMove);
      lanes.removeEventListener('pointerleave', onLeave);
      ruler.removeEventListener('pointerdown', onDown);
      ruler.removeEventListener('pointerup', onUp);
      ruler.removeEventListener('pointercancel', onUp);
      ruler.removeEventListener('keydown', onKey);
    };
  }, []);

  const v1 = [
    {href: refsUrl('/archive'), label: 'Archive', a: 0, b: 13, left: 0, width: 29.5455},
    {href: refsUrl('/channels'), label: 'Channels', a: 13, b: 25, left: 29.5455, width: 27.2727},
    {href: refsUrl('/connect'), label: 'Add to Claude', a: 26.5, b: 36, left: 60.2273, width: 21.5909},
    {href: refsUrl('/pricing'), label: 'Pricing', a: 36, b: 44, left: 81.8182, width: 18.1818},
  ];
  const a1 = [
    {href: refsUrl('/about'), label: 'About', a: 0.5, b: 6.5, left: 1.1364, width: 13.6364},
    {href: refsUrl('/how-we-measure'), label: 'Method', a: 6.5, b: 13, left: 14.7727, width: 14.7727},
    {href: refsUrl('/source-policy'), label: 'Source policy', a: 13, b: 24, left: 29.5455, width: 25},
    {href: refsUrl('/terms'), label: 'Terms', a: 24, b: 30, left: 54.5455, width: 13.6364},
    {href: refsUrl('/privacy'), label: 'Privacy', a: 30, b: 37, left: 68.1818, width: 15.9091},
    {href: 'https://x.com/pratyushrungta', label: 'Contact', a: 37.5, b: 44, left: 85.2273, width: 14.7727, ext: true},
  ];

  return (
    <footer className="lf" data-track="footer" ref={rootRef}>
      <div className="lf-in">
        <a className="lf-wm" href={refsUrl('/')} target="_blank" rel="noopener" onClick={() => ctaClick('footer', 'wordmark')}>
          <i className="lf-sym" aria-hidden="true" />
          <span>refs</span>
        </a>
        <p className="lf-blurb">
          Films that moved people, measured cut by cut. Supercut is Refs’ open-source cutting skill; the footage on this page is public-domain NASA and Wikimedia Commons, credited in sources.md.
        </p>

        <div className="lf-tl">
          <div className="lf-trk" aria-hidden="true">
            <div className="lf-trk-gap" />
            <div className="lf-trk-row"><span className="lf-num">V1</span></div>
            <div className="lf-trk-row"><span className="lf-num">A1</span></div>
          </div>

          <div className="lf-lanes">
            <div className="lf-ruler" data-ruler tabIndex={0} role="slider" aria-label="Footer timeline scrubber" aria-valuemin={0} aria-valuemax={DURATION} aria-valuenow={13}>
              {Array.from({length: DURATION + 1}).map((_, i) => (
                <span key={i} className={`lf-t${i % 10 === 0 ? ' lf-t5' : ''}`} style={{left: `${(i / DURATION) * 100}%`}}>
                  {i > 0 && i < DURATION && i % 10 === 0 && <b className="lf-num">{fmt(i)}</b>}
                  <i />
                </span>
              ))}
            </div>

            <div className="lf-track">
              {v1.map((c) => (
                <div key={c.label} className="lf-clip" data-clip data-a={c.a} data-b={c.b} style={{left: `${c.left}%`, width: `${c.width}%`}}>
                  <a href={c.href} target="_blank" rel="noopener" onClick={() => ctaClick('footer', c.label.toLowerCase())}>
                    <span className="lf-lbl">{c.label}</span>
                  </a>
                </div>
              ))}
            </div>

            <div className="lf-track">
              {a1.map((c) => (
                <div key={c.label} className="lf-clip" data-clip data-a={c.a} data-b={c.b} style={{left: `${c.left}%`, width: `${c.width}%`}}>
                  <a href={c.href} target="_blank" rel="noopener" onClick={() => ctaClick('footer', c.label.toLowerCase())}>
                    <span className="lf-lbl">{c.label}</span>
                    {c.ext && <span className="lf-ext" aria-hidden="true">↗</span>}
                  </a>
                </div>
              ))}
            </div>

            <div className="lf-ph" aria-hidden="true">
              <div className="lf-tc lf-num" data-side="right">00:12</div>
              <div className="lf-ph-h" />
              <div className="lf-ph-l" />
            </div>
          </div>
        </div>

        <div className="lf-foot">
          <span>© 2026 Refs · Supercut is MIT · fonts SIL OFL</span>
          <span className="lf-label">
            <span>END OF REEL</span>
            <i className="lf-dot" aria-hidden="true" />
          </span>
        </div>
      </div>
    </footer>
  );
}

export function App() {
  const [reel, setReel] = useState<ReelId>('facerush');
  const [view, setView] = useState<ViewMode>('video');
  const [muted, setMuted] = useState(true);
  const [paused, setPaused] = useState(false);
  const [shotIdx, setShotIdx] = useState(0);
  const [eng, setEng] = useState<EngineState>(INITIAL_ENGINE);
  const [copied, setCopied] = useState<'prompt' | 'cli' | 'install' | 'step2' | null>(null);
  const [agent, setAgent] = useState<AgentId>('claude');
  const [stripFilter, setStripFilter] = useState<StripFilter>('all');
  const [drawerOpen, setDrawerOpen] = useState(false);

  const frameImgRef = useRef<HTMLElement | null>(null);
  const clipRefs = useRef<(HTMLVideoElement | null)[]>([]);
  const flashRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const stripRef = useRef<HTMLDivElement>(null);

  const audioCtxRef = useRef<AudioContext | null>(null);
  const shotIdxRef = useRef(0);
  const shotStartMsRef = useRef(performance.now());
  const flashStartMsRef = useRef(0);
  const mutedRef = useRef(muted);
  mutedRef.current = muted;
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  const meta = REELS[reel];
  const isClips = reel === 'clips';
  const isRush = reel === 'facerush';
  const visualReel = isClips || isRush ? null : (reel as VisualReelId);
  const shots = shotsFor(reel, eng);
  const proof = proofFor(reel, eng);
  const aspect = eng.aspect[reel];
  const currentShot = shots[Math.min(shotIdx, shots.length - 1)] ?? shots[0];

  const folder = visualReel ? frameFolderFor(visualReel, eng) : null;
  const currentFrameSrc = folder ? `/demo/frames/${folder}/${String(Math.min(shotIdx, shots.length - 1)).padStart(2, '0')}.jpg` : '';

  const playCutAudio = (strong = true) => {
    if (mutedRef.current) return;
    try {
      const Ctx = window.AudioContext || (window as unknown as {webkitAudioContext: typeof AudioContext}).webkitAudioContext;
      if (!Ctx) return;
      if (!audioCtxRef.current) audioCtxRef.current = new Ctx();
      const ctx = audioCtxRef.current;
      if (ctx.state === 'suspended') ctx.resume().catch(() => {});
      const now = ctx.currentTime;

      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(strong ? 132 : 98, now);
      osc.frequency.exponentialRampToValueAtTime(42, now + 0.085);
      gain.gain.setValueAtTime(strong ? 0.24 : 0.14, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.095);
      osc.connect(gain).connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.1);

      const click = ctx.createOscillator();
      const cGain = ctx.createGain();
      click.type = 'triangle';
      click.frequency.setValueAtTime(920, now);
      click.frequency.exponentialRampToValueAtTime(240, now + 0.025);
      cGain.gain.setValueAtTime(0.055, now);
      cGain.gain.exponentialRampToValueAtTime(0.001, now + 0.03);
      click.connect(cGain).connect(ctx.destination);
      click.start(now);
      click.stop(now + 0.035);
    } catch { /* audio context unavailable */ }
  };

  useEffect(() => {
    trackScrollDepth();
    trackEngagement();
    trackSectionViews(['top', 'reels', 'how', 'upsell', 'footer']);
  }, []);

  // Every Tweak change: which setting, its new value, on which reel (enabledClips has its own event)
  const prevEng = useRef(eng);
  useEffect(() => {
    const prev = prevEng.current;
    prevEng.current = eng;
    if (prev === eng) return;
    for (const k of Object.keys(eng) as (keyof EngineState)[]) {
      if (k === 'enabledClips' || prev[k] === eng[k]) continue;
      const a = prev[k] as unknown, b = eng[k] as unknown;
      if (b && typeof b === 'object' && !Array.isArray(b) && a && typeof a === 'object') {
        for (const sub of Object.keys(b)) {
          const av = (a as Record<string, unknown>)[sub], bv = (b as Record<string, unknown>)[sub];
          if (av !== bv) track('supercut_tweak_changed', {setting: k, value: bv, reel: sub});
        }
      } else track('supercut_tweak_changed', {setting: k, value: b, reel});
    }
  }, [eng]); // eslint-disable-line react-hooks/exhaustive-deps

  // Video / proof-sheet view switches (reel changes are tracked in selectReel)
  const prevView = useRef(view);
  useEffect(() => {
    if (prevView.current !== view) track('supercut_view_changed', {view, reel});
    prevView.current = view;
  }, [view]); // eslint-disable-line react-hooks/exhaustive-deps

  // Preload active reel frame sequence for instantaneous cuts
  useEffect(() => {
    if (!folder) return;
    for (let i = 0; i < shots.length; i++) {
      const im = new Image();
      im.src = `/demo/frames/${folder}/${String(i).padStart(2, '0')}.jpg`;
    }
  }, [folder, shots.length]);

  // The circle reel's shots are clips: the active one plays from its start on every cut, the others wait
  useEffect(() => {
    if (reel !== 'circle') return;
    clipRefs.current.forEach((v, i) => {
      if (!v) return;
      if (i === shotIdx && !paused && view === 'video') {
        try { v.currentTime = 0; } catch { /* not loaded yet */ }
        v.play().catch(() => {});
      } else {
        v.pause();
      }
    });
  }, [reel, shotIdx, paused, view, folder]);

  // Live 60fps cut & push-in engine for the 4 visual match-cut reels
  useEffect(() => {
    if (!visualReel) return;
    const bpm = eng.bpm[visualReel];
    // the circle reel is moving footage: a shot holds two beats so its motion reads
    const beatMs = 60000 / bpm;
    const pushMax = eng.push[visualReel] / 100;
    const flashOn = eng.flash[visualReel];
    let raf = 0;

    const tick = (now: number) => {
      if (!pausedRef.current && view === 'video') {
        const elapsed = now - shotStartMsRef.current;
        if (elapsed >= beatMs) {
          const next = (shotIdxRef.current + 1) % shots.length;
          shotIdxRef.current = next;
          shotStartMsRef.current = now;
          if (flashOn) flashStartMsRef.current = now;
          setShotIdx(next);
          playCutAudio(next % 2 === 0);
        }
        const prog = Math.min(1, Math.max(0, (now - shotStartMsRef.current) / beatMs));
        if (frameImgRef.current) {
          const z = 1 + pushMax * prog;
          frameImgRef.current.style.transform = `scale(${z.toFixed(4)})`;
        }
        if (flashRef.current) {
          const fElapsed = now - flashStartMsRef.current;
          if (flashOn && fElapsed >= 0 && fElapsed < 75) {
            flashRef.current.style.opacity = String((1 - fElapsed / 75) * 0.42);
          } else if (flashRef.current.style.opacity !== '0') {
            flashRef.current.style.opacity = '0';
          }
        }
      } else if (flashRef.current && flashRef.current.style.opacity !== '0') {
        flashRef.current.style.opacity = '0';
      }
      raf = requestAnimationFrame(tick);
    };

    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [visualReel, eng.bpm, eng.push, eng.flash, shots.length, view]);

  // Live NASA video clip engine (tracks active shot, speed, single-clip loop, and enabled clip skipping)
  useEffect(() => {
    if (!isClips) return;
    const el = videoRef.current;
    if (!el) return;
    el.playbackRate = eng.clipSpeed;
    el.play().catch(() => {});

    let raf = 0;
    const tick = () => {
      const t = el.currentTime;
      const locked = NASA_CLIPS[shotIdxRef.current];
      if (eng.loopClip && locked && eng.enabledClips[locked.n] && (t >= locked.end - 0.08 || t < locked.t)) {
        el.currentTime = locked.t + 0.03;
        raf = requestAnimationFrame(tick);
        return;
      }
      let idx = 0;
      for (let i = 0; i < NASA_CLIPS.length; i++) {
        if (t >= NASA_CLIPS[i].t) idx = i;
      }
      if (!eng.enabledClips[idx]) {
        const nextEnabled = NASA_CLIPS.findIndex((c, k) => k > idx && eng.enabledClips[k]);
        const target = nextEnabled >= 0 ? nextEnabled : eng.enabledClips.findIndex(Boolean);
        if (target >= 0) {
          el.currentTime = NASA_CLIPS[target].t + 0.04;
          idx = target;
        }
      }
      if (idx !== shotIdxRef.current) {
        shotIdxRef.current = idx;
        setShotIdx(idx);
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [isClips, eng.clipSpeed, eng.loopClip, eng.enabledClips]);

  // Face rush is one finished video: speed follows the Tweak panel, nothing else is driven
  useEffect(() => {
    if (!isRush) return;
    const el = videoRef.current;
    if (!el) return;
    el.playbackRate = eng.clipSpeed;
    el.play().catch(() => {});
  }, [isRush, eng.clipSpeed]);

  const selectReel = (nextReel: ReelId, nextView: ViewMode = 'video', via = 'tab') => {
    setReel(nextReel);
    setView(nextReel === 'clips' ? 'video' : nextView);
    shotIdxRef.current = 0;
    shotStartMsRef.current = performance.now();
    flashStartMsRef.current = 0;
    setShotIdx(0);
    setPaused(false);
    track('supercut_reel_selected', {reel: nextReel, view: nextView, via, from: reel});
    prevView.current = nextReel === 'clips' ? 'video' : nextView;
  };

  const stepReel = (dir: -1 | 1) => {
    const i = REEL_ORDER.indexOf(reel);
    selectReel(REEL_ORDER[(i + dir + REEL_ORDER.length) % REEL_ORDER.length], 'video', dir > 0 ? 'next' : 'prev');
  };

  const seekShot = (idx: number, where = 'player') => {
    track('supercut_shot_jumped', {shot: idx, reel, where});
    setView('video');
    shotIdxRef.current = idx;
    shotStartMsRef.current = performance.now();
    setShotIdx(idx);
    if (isRush) {
      if (videoRef.current) { videoRef.current.currentTime = 0; videoRef.current.play().catch(() => {}); }
      setPaused(false);
    } else if (visualReel) {
      if (eng.flash[visualReel]) flashStartMsRef.current = performance.now();
      playCutAudio(true);
    } else if (videoRef.current) {
      videoRef.current.currentTime = NASA_CLIPS[idx].t + 0.04;
      videoRef.current.play().catch(() => {});
      setPaused(false);
    }
  };

  const togglePlay = () => {
    track('supercut_play_toggled', {action: paused || videoRef.current?.paused ? 'play' : 'pause', reel});
    if ((isClips || isRush) && videoRef.current) {
      if (videoRef.current.paused) {
        videoRef.current.play().catch(() => {});
        setPaused(false);
      } else {
        videoRef.current.pause();
        setPaused(true);
      }
      return;
    }
    const nextPaused = !paused;
    setPaused(nextPaused);
    if (!nextPaused) shotStartMsRef.current = performance.now();
  };

  const replay = () => {
    track('supercut_replayed', {reel});
    setView('video');
    shotIdxRef.current = 0;
    shotStartMsRef.current = performance.now();
    setShotIdx(0);
    setPaused(false);
    if ((isClips || isRush) && videoRef.current) {
      videoRef.current.currentTime = 0;
      videoRef.current.play().catch(() => {});
    } else {
      playCutAudio(true);
    }
  };

  const toggleMute = () => {
    const next = !muted;
    setMuted(next);
    if (videoRef.current) videoRef.current.muted = next;
    if (next) track('supercut_sound_off', {reel});
    if (!next) {
      track('supercut_sound_on', {reel});
      if (visualReel) {
        mutedRef.current = false;
        playCutAudio(true);
      }
    }
  };

  const toggleClipEnabled = (idx: number) => {
    track('supercut_clip_toggled', {clip: idx, enabled: !eng.enabledClips[idx]});
    setEng((prev) => {
      const next = [...prev.enabledClips];
      const activeCount = next.filter(Boolean).length;
      if (next[idx] && activeCount <= 1) return prev;
      next[idx] = !next[idx];
      return {...prev, enabledClips: next};
    });
  };

  const doCopy = async (what: 'prompt' | 'cli' | 'install' | 'step2', content: string, where = 'page') => {
    let ok = true;
    try { await navigator.clipboard.writeText(content); } catch { ok = false; /* clipboard blocked */ }
    track('supercut_copied', {what, reel, where, ok, ...(what === 'install' ? {agent} : {}), ...(what === 'prompt' || what === 'cli' ? {view} : {})});
    setCopied(what);
    setTimeout(() => setCopied((prev) => (prev === what ? null : prev)), 1500);
  };

  const activeBpm = visualReel ? eng.bpm[visualReel] : 100;
  const promptText = buildPrompt(reel, eng, view);
  const cliText = buildCli(reel, eng);
  const filteredStrip = STRIP_ITEMS.filter((it) => stripFilter === 'all' || (stripFilter === 'reel' ? it.kind === 'Reel' : it.kind === 'Proof'));

  const renderTweakControls = () => (
    <div className="tw-rows">
      {reel === 'cinema' && (
        <div className="tw-col">
          <div className="tw-top"><span className="tw-lab">Sign word</span></div>
          <div className="seg small" role="group" aria-label="Sign word">
            {(['CINEMA', 'CAFE', 'STOP'] as SignWord[]).map((w) => (
              <button
                key={w}
                type="button"
                aria-pressed={eng.signWord === w}
                onClick={() => {
                  setEng((p) => ({...p, signWord: w}));
                  shotIdxRef.current = 0;
                  shotStartMsRef.current = performance.now();
                  setShotIdx(0);
                }}
              >
                {w}
              </button>
            ))}
          </div>
        </div>
      )}

      {reel === 'launch' && (
        <div className="tw-col">
          <div className="tw-top"><span className="tw-lab">Highlight</span></div>
          <div className="seg small" role="group" aria-label="Word highlight style">
            {(['box', 'outline', 'marker', 'none'] as HighlightMode[]).map((h) => (
              <button key={h} type="button" aria-pressed={eng.highlight === h} onClick={() => setEng((p) => ({...p, highlight: h}))}>
                {h}
              </button>
            ))}
          </div>
        </div>
      )}

      {(reel === 'circle' || reel === 'pioneers') && (
        <div className="tw-row">
          <span className="tw-lab">Anchor</span>
          <div className="seg small" role="group" aria-label="Alignment anchor">
            {reel === 'circle' ? (
              <>
                <button type="button" aria-pressed={eng.circleAnchor === 'circle'} onClick={() => setEng((p) => ({...p, circleAnchor: 'circle'}))}>circle</button>
                <button type="button" aria-pressed={eng.circleAnchor === 'center'} onClick={() => setEng((p) => ({...p, circleAnchor: 'center'}))}>center</button>
              </>
            ) : (
              <>
                <button type="button" aria-pressed={eng.eyeAnchor === 'face'} onClick={() => setEng((p) => ({...p, eyeAnchor: 'face'}))}>face</button>
                <button type="button" aria-pressed={eng.eyeAnchor === 'center'} onClick={() => setEng((p) => ({...p, eyeAnchor: 'center'}))}>center</button>
              </>
            )}
          </div>
        </div>
      )}

      {visualReel ? (
        <div className="tw-row">
          <span className="tw-lab">BPM</span>
          <div className="step-ctl">
            <button
              type="button"
              className="step-btn"
              aria-label="Decrease BPM"
              onClick={() => setEng((p) => ({...p, bpm: {...p.bpm, [visualReel]: Math.max(90, p.bpm[visualReel] - 5)}}))}
            >
              −
            </button>
            <span className="step-num">{eng.bpm[visualReel]}</span>
            <button
              type="button"
              className="step-btn"
              aria-label="Increase BPM"
              onClick={() => setEng((p) => ({...p, bpm: {...p.bpm, [visualReel]: Math.min(210, p.bpm[visualReel] + 5)}}))}
            >
              +
            </button>
          </div>
        </div>
      ) : (
        <div className="tw-row">
          <span className="tw-lab">Speed</span>
          <div className="seg small" role="group" aria-label="Playback speed">
            {([0.85, 1, 1.15] as const).map((sp) => (
              <button key={sp} type="button" aria-pressed={eng.clipSpeed === sp} onClick={() => setEng((p) => ({...p, clipSpeed: sp}))}>
                {sp}×
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="tw-row">
        <span className="tw-lab">Aspect</span>
        <div className="seg small" role="group" aria-label="Aspect ratio">
          {(['16:9', '9:16', '1:1'] as Aspect[]).map((asp) => (
            <button key={asp} type="button" aria-pressed={aspect === asp} onClick={() => setEng((p) => ({...p, aspect: {...p.aspect, [reel]: asp}}))}>
              {asp}
            </button>
          ))}
        </div>
      </div>

      {visualReel && (
        <>
          <div className="tw-row">
            <span className="tw-lab">Push-in</span>
            <div className="seg small" role="group" aria-label="Push-in zoom">
              {([0, 8, 16] as const).map((pz) => (
                <button key={pz} type="button" aria-pressed={eng.push[visualReel] === pz} onClick={() => setEng((p) => ({...p, push: {...p.push, [visualReel]: pz}}))}>
                  {pz}%
                </button>
              ))}
            </div>
          </div>

          <div className="tw-row">
            <span className="tw-lab">Flash on cut</span>
            <button
              type="button"
              role="switch"
              className="switch"
              aria-checked={eng.flash[visualReel]}
              aria-label="Flash on cut"
              onClick={() => setEng((p) => ({...p, flash: {...p.flash, [visualReel]: !p.flash[visualReel]}}))}
            >
              <i />
            </button>
          </div>

          <div className="tw-row">
            <span className="tw-lab">Lock guides</span>
            <button
              type="button"
              role="switch"
              className="switch"
              aria-checked={eng.guides[visualReel]}
              aria-label="Show alignment guides"
              onClick={() => setEng((p) => ({...p, guides: {...p.guides, [visualReel]: !p.guides[visualReel]}}))}
            >
              <i />
            </button>
          </div>
        </>
      )}

      {proof && (
        <div className="tw-row">
          <span className="tw-lab">Proof sheet</span>
          <button
            type="button"
            role="switch"
            className="switch"
            aria-checked={view === 'sheet'}
            aria-label="Show contact proof sheet"
            onClick={() => setView((v) => (v === 'sheet' ? 'video' : 'sheet'))}
          >
            <i />
          </button>
        </div>
      )}

      {isClips && (
        <>
          <div className="tw-row">
            <span className="tw-lab">Loop clip</span>
            <button
              type="button"
              role="switch"
              className="switch"
              aria-checked={eng.loopClip}
              aria-label="Loop selected clip"
              onClick={() => setEng((p) => ({...p, loopClip: !p.loopClip}))}
            >
              <i />
            </button>
          </div>

          <div className="tw-col">
            <div className="tw-top"><span className="tw-lab">Clips</span></div>
            <div className="clip-list">
              {NASA_CLIPS.map((c) => (
                <div key={c.n} className="clip-item" data-now={shotIdx === c.n} data-off={!eng.enabledClips[c.n]}>
                  <button type="button" className="clip-jump" onClick={() => seekShot(c.n, 'clip_list')}>
                    {c.n + 1}. {c.label}
                  </button>
                  <button
                    type="button"
                    className="clip-tog"
                    aria-pressed={eng.enabledClips[c.n]}
                    aria-label={`Toggle ${c.label}`}
                    onClick={() => toggleClipEnabled(c.n)}
                  >
                    {eng.enabledClips[c.n] ? 'On' : 'Off'}
                  </button>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );

  return (
    <>
      <div className="rbf">
        <a href={refsUrl('/pricing').replace('from=supercut', 'from=supercut-offer') + '&cycle=yearly'} target="_blank" rel="noopener" onClick={() => ctaClick('header', 'offer_bar', {offer: 'first_year_50'})}>
          <span className="rbf-pitch">
            <span className="rbf-long">Like this? Refs has <b className="rbf-num">12,000+</b> films taken apart shot by shot.</span>
            <span className="rbf-short"><b className="rbf-num">12,000+</b> films, shot by shot</span>
          </span>
          <span className="rbf-go">Get Refs at 50% off</span>
        </a>
      </div>

      <header className="top" id="top">
        <div className="brand-wrap">
          <a className="brand" href={refsUrl('/')} target="_blank" rel="noopener" aria-label="Refs" onClick={() => ctaClick('header', 'brand')}>
            <img src="/brand/refs-symbol-white.svg" alt="" width="18" height="20" />
            <span>refs</span>
          </a>
          <span className="brand-sep" aria-hidden="true">/</span>
          <a className="brand-sub" href="#top" onClick={() => track('supercut_nav_clicked', {to: 'top'})}>supercut</a>
        </div>

        <nav aria-label="Primary">
          <a href="#reels" onClick={() => track('supercut_nav_clicked', {to: 'reels'})}>Reels</a>
          <a href="#how" onClick={() => track('supercut_nav_clicked', {to: 'how'})}>How it works</a>
          <a className="pill ghost" href={REPO_URL} target="_blank" rel="noopener" onClick={() => track('supercut_github_clicked', {where: 'nav'})}>
            <IcoGitHub />
            <span>GitHub</span>
          </a>
        </nav>
      </header>

      <main>
        <section className="hero" aria-label="Supercut live showcase">
          <div className="hero-head up">
            <h1 aria-label="Supercuts locked on faces, circles, signs, eyes, headlines and speech, on the beat.">
              <span className="l1">Supercuts locked on</span>
              <span className="l2">
                <span key={reel} className="word">{meta.word}</span>
              </span>
            </h1>
          </div>

          <div className="stage up" style={{'--d': '70ms'} as React.CSSProperties}>
            <div className="halftone hero-halo" aria-hidden="true" />

            <div className="stage-grid">
              <div className="now dsk">
                <p className="now-kicker">NOW SHOWING {meta.num} / 06</p>
                <h2>{meta.name}</h2>
                <div className="tags">
                  {meta.tags.map((t) => (
                    <span key={t.label} className={`tag${t.ice ? ' ice' : ''}`}>{t.label}</span>
                  ))}
                </div>
                <p className="now-desc">{meta.desc}</p>
                <span className="cmd-chip">{meta.subcmd}</span>
              </div>

              <div className="monitor-col">
                <div className="monitor-wrap">
                  <button type="button" className="nav-arrow prev" aria-label="Previous reel" onClick={() => stepReel(-1)}>
                    ‹
                  </button>

                  <div className="monitor" data-aspect={aspect}>
                    <div className="monitor-bezel">
                      <div className="screen" data-aspect={aspect}>
                        {reel === 'circle' && folder ? (
                          <div ref={(el) => { frameImgRef.current = el; }} className="live-frame live-stack" role="img" aria-label={`${meta.name}: ${currentShot.label}`}>
                            {shots.map((_, i) => (
                              <video
                                key={`${folder}-${i}`}
                                ref={(el) => { clipRefs.current[i] = el; }}
                                className={i === Math.min(shotIdx, shots.length - 1) ? 'on' : undefined}
                                src={`/demo/clips/${folder}/${String(i).padStart(2, '0')}.mp4`}
                                poster={`/demo/frames/${folder}/${String(i).padStart(2, '0')}.jpg`}
                                muted
                                playsInline
                                preload="auto"
                                aria-hidden="true"
                              />
                            ))}
                          </div>
                        ) : visualReel ? (
                          <img
                            ref={(el) => { frameImgRef.current = el; }}
                            className="live-frame"
                            src={currentFrameSrc}
                            alt={`${meta.name}: ${currentShot.label}`}
                          />
                        ) : (
                          <video
                            key={reel}
                            ref={videoRef}
                            src={isRush ? '/demo/facerush-8years.mp4' : '/demo/clips-demo.mp4'}
                            poster={isRush ? '/demo/facerush-poster.jpg' : '/demo/clips-poster.jpg'}
                            muted={muted}
                            loop
                            playsInline
                            autoPlay
                            preload="auto"
                            aria-label={isRush ? 'Supercut face rush: 42 weekly addresses, 2009 to 2017' : 'Supercut NASA clips compilation'}
                          />
                        )}

                        <div ref={flashRef} className="flash-overlay" aria-hidden="true" />

                        {proof && (
                          <div className={`sheet-layer${view === 'sheet' ? ' on' : ''}`} aria-hidden={view !== 'sheet'}>
                            <img src={proof.src} width={proof.w} height={proof.h} decoding="async" alt={`${meta.name} alignment proof sheet`} />
                          </div>
                        )}

                        {visualReel && eng.guides[visualReel] && view === 'video' && (
                          <div className="lock-guide" aria-hidden="true">
                            <div className={`guide-xh${visualReel === 'pioneers' ? ' eye' : ''}`} />
                            <div className="guide-xv" />
                            {visualReel === 'circle' && <div className="guide-ring" />}
                            {visualReel === 'cinema' && <div className="guide-ocr" />}
                            {visualReel === 'pioneers' && <div className="guide-eye" />}
                            {visualReel === 'launch' && <div className="guide-ink" />}
                          </div>
                        )}

                        <div className="hud-top">
                          <span className="hud-pill">
                            {view === 'sheet' ? `Proof · ${isRush ? 42 : shots.length} ${isRush ? 'faces' : 'frames'}` : `${currentShot.label} · ${currentShot.detail}`}
                          </span>
                          <span className="hud-pill hud-bpm">
                            <i
                              className={`beat-dot${paused ? ' paused' : ''}`}
                              style={{'--beat-dur': `${(60 / activeBpm).toFixed(3)}s`} as React.CSSProperties}
                            />
                            {visualReel ? `${activeBpm} BPM` : isRush ? '2–6 FRAMES' : '−16 LUFS'}
                          </span>
                        </div>

                        <div className="ctl">
                          <button type="button" className="round sound-btn" onClick={toggleMute}>
                            {muted ? (aspect === '9:16' ? 'Sound' : 'Tap for sound') : 'Sound on'}
                          </button>
                          <div className="grow" />
                          {proof && (
                            <button
                              type="button"
                              className="round proof-btn"
                              aria-pressed={view === 'sheet'}
                              onClick={() => setView((v) => (v === 'sheet' ? 'video' : 'sheet'))}
                            >
                              {view === 'sheet' ? 'Watch' : (aspect === '9:16' ? 'Proof' : 'Proof sheet')}
                            </button>
                          )}
                          <button type="button" className="round ico dsk dsk-ctl" aria-label="Replay reel" onClick={replay}>
                            ↺
                          </button>
                          <button type="button" className="round ico" aria-label={paused ? 'Play reel' : 'Pause reel'} onClick={togglePlay}>
                            {paused ? '▶' : '❚❚'}
                          </button>
                        </div>

                        <div className="shot-ticks" role="group" hidden={shots.length < 2} aria-label="Jump to cut">
                          {shots.map((s, idx) => (
                            <button
                              key={s.label}
                              type="button"
                              className="tick-hit"
                              title={s.label}
                              aria-label={`Jump to ${s.label}`}
                              data-past={view === 'video' && idx < shotIdx}
                              data-now={view === 'video' && idx === shotIdx}
                              onClick={() => seekShot(idx)}
                            >
                              <i />
                            </button>
                          ))}
                        </div>
                      </div>
                    </div>
                  </div>

                  <button type="button" className="nav-arrow next" aria-label="Next reel" onClick={() => stepReel(1)}>
                    ›
                  </button>
                </div>
              </div>

              <aside className="tweak-card dsk" aria-label={`Tweak ${meta.name}`}>
                <div className="tw-head">
                  <span>TWEAK · {meta.name.toUpperCase()}</span>
                  {isClips && <span className="tw-badge">−16 LUFS</span>}
                </div>
                {renderTweakControls()}
              </aside>
            </div>
          </div>

          <div className="now now-compact">
            <p className="now-kicker">NOW SHOWING {meta.num} / 06</p>
            <h2>{meta.name}</h2>
            <div className="tags">
              {meta.tags.map((t) => (
                <span key={t.label} className={`tag${t.ice ? ' ice' : ''}`}>{t.label}</span>
              ))}
            </div>
            <p className="now-desc">{meta.desc}</p>
            <span className="cmd-chip">{meta.subcmd}</span>
          </div>

          <p className="sub">
            Six ways to cut real footage for Claude Code. Open source, runs on your Mac. Every frame on this page is real output.
          </p>

          <div className="cta">
            <button type="button" className="pill primary big" onClick={() => doCopy('prompt', promptText, 'hero')}>
              {copied === 'prompt' ? <IcoCheck /> : <IcoCopy />}
              <span>{copied === 'prompt' ? 'Copied prompt' : 'Copy prompt'}</span>
            </button>
            <div className="cta-sub">
              <button type="button" className="txt" onClick={() => doCopy('cli', cliText)}>
                {copied === 'cli' ? 'Copied CLI' : 'Copy CLI'}
              </button>
              <a className="txt" href="#how" onClick={() => track('supercut_nav_clicked', {to: 'how', where: 'hero_install'})}>Install</a>
            </div>
          </div>

          <p className="credit">
            Circle lock: clips from <a href="https://mixkit.co/" target="_blank" rel="noopener noreferrer" onClick={() => track('supercut_credit_clicked', {source: 'mixkit'})}>Mixkit</a> (free licence); lens aperture by <a href="https://commons.wikimedia.org/wiki/File:Hasselblad_L3D-100c_-_aperture_VNr%C2%B00011.webm" target="_blank" rel="noopener noreferrer" onClick={() => track('supercut_credit_clicked', {source: 'commons'})}>D-Kuru</a> (CC BY-SA 4.0); Earth and Sun: NASA, public domain. Signs &amp; portraits: Wikimedia Commons. Films: NASA, public domain. Face rush: 42 presidential weekly addresses via Wikimedia Commons, public domain (US federal government). Full credits in sources.md.
          </p>
        </section>

        <section className="strip-sec" id="reels">
          <div className="strip-head">
            <div>
              <p className="kicker"><span>PROOF &amp; REELS</span> · ALL REAL OUTPUT</p>
              <h2>Six reels. Five proof sheets.</h2>
            </div>

            <div className="strip-tools">
              <div className="chips" role="group" aria-label="Filter showcase items">
                <button type="button" className="chip" aria-pressed={stripFilter === 'all'} onClick={() => { setStripFilter('all'); track('supercut_strip_filtered', {filter: 'all'}); }}>
                  All <small>11</small>
                </button>
                <button type="button" className="chip" aria-pressed={stripFilter === 'reel'} onClick={() => { setStripFilter('reel'); track('supercut_strip_filtered', {filter: 'reel'}); }}>
                  Reels <small>6</small>
                </button>
                <button type="button" className="chip" aria-pressed={stripFilter === 'proof'} onClick={() => { setStripFilter('proof'); track('supercut_strip_filtered', {filter: 'proof'}); }}>
                  Proof <small>5</small>
                </button>
              </div>
              <div className="arrows">
                <button
                  type="button"
                  className="round-btn"
                  aria-label="Scroll strip left"
                  onClick={() => { stripRef.current?.scrollBy({left: -420, behavior: 'smooth'}); track('supercut_strip_scrolled', {dir: 'prev'}); }}
                >
                  ‹
                </button>
                <button
                  type="button"
                  className="round-btn"
                  aria-label="Scroll strip right"
                  onClick={() => { stripRef.current?.scrollBy({left: 420, behavior: 'smooth'}); track('supercut_strip_scrolled', {dir: 'next'}); }}
                >
                  ›
                </button>
              </div>
            </div>
          </div>

          <div className="strip-mask">
            <div className="strip" ref={stripRef}>
              {filteredStrip.map((item) => {
                const isSelected = item.reel === reel && item.view === view;
                return (
                  <button
                    key={item.id}
                    type="button"
                    className="f"
                    aria-pressed={isSelected}
                    onClick={() => {
                      track('supercut_strip_item_clicked', {item: item.id, kind: item.kind});
                      selectReel(item.reel, item.view, 'strip');
                      document.getElementById('top')?.scrollIntoView({behavior: 'smooth'});
                    }}
                    onMouseEnter={(e) => {
                      const v = e.currentTarget.querySelector('video');
                      v?.play().catch(() => {});
                    }}
                    onMouseLeave={(e) => {
                      const v = e.currentTarget.querySelector('video');
                      if (v) { v.pause(); v.currentTime = 0; }
                    }}
                  >
                    <span className={`fr${item.kind === 'Proof' ? ' proof' : ''}`}>
                      <img src={item.thumb} alt={`${item.title} preview`} />
                      {item.video && <video src={item.video} poster={item.thumb} muted loop playsInline preload="none" />}
                      {item.kind === 'Proof' && <span className="bh">PROOF</span>}
                    </span>
                    <span className="lab"><b>{item.title}</b></span>
                    <span className="cat">{item.meta}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        <section className="how" id="how">
          <div className="halftone how-halo" aria-hidden="true" />
          <div className="sec-head">
            <p className="kicker"><span>LOCAL WORKFLOW</span> · NO API KEYS</p>
            <h2>Three steps. No upload, no key.</h2>
          </div>

          <ol>
            <li>
              <div className="halftone step-corner" aria-hidden="true" />
              <div className="n">01</div>
              <h3>Install it</h3>
              <p>Clone Supercut into your agent’s skills folder. One line.</p>
              <div className="term">
                <div className="term-bar">
                  <i /><i /><i />
                  <div className="seg small" role="group" aria-label="Agent directory">
                    <button type="button" aria-pressed={agent === 'claude'} onClick={() => { setAgent('claude'); track('supercut_agent_selected', {agent: 'claude'}); }}>Claude Code</button>
                    <button type="button" aria-pressed={agent === 'codex'} onClick={() => { setAgent('codex'); track('supercut_agent_selected', {agent: 'codex'}); }}>Codex</button>
                  </div>
                </div>
                <div className="term-line">
                  <code><span className="ps">$</span>{INSTALL_CMDS[agent]}</code>
                  <button
                    type="button"
                    className="copy-ico"
                    aria-label="Copy install command"
                    onClick={() => doCopy('install', INSTALL_CMDS[agent])}
                  >
                    {copied === 'install' ? <IcoCheck /> : <IcoCopy />}
                  </button>
                </div>
              </div>
            </li>

            <li>
              <div className="halftone step-corner" aria-hidden="true" />
              <div className="n">02</div>
              <h3>Give it a shape, word or name</h3>
              <p>It detects circles, real signs, pupils, websites or speech, measures every frame and cuts on the beat.</p>
              <div className="term">
                <div className="term-line">
                  <code><span className="ps">›</span>make a circle match cut from my photos</code>
                  <button
                    type="button"
                    className="copy-ico"
                    aria-label="Copy example prompt"
                    onClick={() => doCopy('step2', 'make a circle match cut from my photos')}
                  >
                    {copied === 'step2' ? <IcoCheck /> : <IcoCopy />}
                  </button>
                </div>
              </div>
            </li>

            <li>
              <div className="halftone step-corner" aria-hidden="true" />
              <div className="n">03</div>
              <h3>Check the proof, take the timeline</h3>
              <p>Tweak any property above and hit <b>Copy prompt</b>. Approve the proof sheet, then take the MP4 and timeline.</p>
              <div className="term files" aria-label="Exported files">
                <div className="term-file"><span>circles.mp4</span><span>Beat-locked H.264</span></div>
                <div className="term-file"><span>circles.xml</span><span>Premiere · Resolve</span></div>
                <div className="term-file"><span>sources.md</span><span>Full credits</span></div>
              </div>
            </li>
          </ol>

          <p className="deps-note">
            Needs <code>ffmpeg</code> and <code>uv</code> on macOS. Clips add <code>yt-dlp</code> and <code>node</code>. <code>bash scripts/doctor.sh</code> checks it.
          </p>
        </section>

        <section className="upsell" data-track="upsell" aria-label="Refs full film platform">
          <div className="up-in">
            <div className="halftone up-l" aria-hidden="true" />
            <div className="halftone up-r" aria-hidden="true" />

            <div className="reel">
              <RefsMarqueeRow films={REFS_FILMS.slice(0, 6)} />
              <RefsMarqueeRow films={REFS_FILMS.slice(6)} reverse />
            </div>

            <p className="kicker">BY REFS · PLAN THE WHOLE FILM</p>
            <h2>
              A supercut is one move.<br />
              <span>Refs has the whole film.</span>
            </h2>
            <p className="up-sub">
              12,000+ launch videos, demos, explainers and UGC ads taken apart shot by shot: timing, cuts, palette, type, motion and sound, each with a written blueprint. Plug it into Claude and it plans your video from real references.
            </p>

            <ul className="up-facts">
              <li><b>12,000+</b><span>films, measured</span></li>
              <li><b>15</b><span>plates per film</span></li>
              <li><b>MCP</b><span>for Claude Code, Codex, Cursor</span></li>
            </ul>

            <div className="up-cta">
              <a className="pill primary big" href={refsUrl('/')} target="_blank" rel="noopener" onClick={() => ctaClick('upsell', 'explore')}>
                Explore Refs
              </a>
              <a className="pill ghost big" href={refsUrl('/connect')} target="_blank" rel="noopener" onClick={() => ctaClick('upsell', 'connect')}>
                Add Refs to Claude
              </a>
            </div>
          </div>
        </section>
      </main>

      <TimelineFooter />

      <div className="bar">
        <div className="bar-name">
          <b>{meta.name}</b>
          <span>{meta.tags[1]?.label ?? meta.tags[0]?.label}</span>
        </div>
        <button type="button" className="round ico" aria-label={`Tweak ${meta.name}`} onClick={() => { setDrawerOpen(true); track('supercut_tweak_opened', {reel, where: 'mobile_bar'}); }}>
          <IcoSliders />
        </button>
        <button type="button" className="pill primary" onClick={() => doCopy('prompt', promptText, 'mobile_bar')}>
          {copied === 'prompt' ? 'Copied' : 'Copy prompt'}
        </button>
      </div>

      <div className={`drawer${drawerOpen ? ' open' : ''}`} role="dialog" aria-label={`Tweak ${meta.name}`} aria-hidden={!drawerOpen}>
        <div className="grab"><i /></div>
        <div className="dhead">
          <h2>Tweak · {meta.name}</h2>
          <button type="button" className="round" onClick={() => { setDrawerOpen(false); track('supercut_tweak_closed', {reel}); }}>Done</button>
        </div>
        <div className="dbody">
          {renderTweakControls()}
        </div>
      </div>
    </>
  );
}
