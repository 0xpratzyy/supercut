import React from 'react';
import {Composition} from 'remotion';
import {Overlay, type Timeline} from './Overlay';
import {Shot} from './Shot';
import {Demo, mock} from './Demo';

const empty: Timeline = {title: '', subject: '', aspect: '16:9', width: 1920, height: 1080, fps: 30, title_s: 2.4, end_s: 2.4, duration: 1, clips: []};

export const Root: React.FC = () => (
  <>
  <Composition id="Demo" component={Demo} width={1280} height={720} fps={30} durationInFrames={Math.round((mock.title_s + mock.duration + mock.end_s) * 30)} />
  <Composition id="Shot" component={Shot as React.FC<any>} width={1440} height={900} fps={1} durationInFrames={1} defaultProps={{url: 'http://localhost:4174/'}} />
  <Composition
    id="Overlay"
    component={Overlay as React.FC<any>}
    width={1920}
    height={1080}
    fps={30}
    durationInFrames={30}
    defaultProps={{timeline: empty}}
    calculateMetadata={({props}: {props: any}) => {
      const t = props.timeline as Timeline;
      return {
        width: t.width,
        height: t.height,
        fps: t.fps,
        durationInFrames: Math.round((t.title_s + t.duration + t.end_s) * t.fps),
      };
    }}
  />
  </>
);
