import React from 'react';
import {AbsoluteFill, continueRender, delayRender} from 'remotion';

// Dev tool: screenshot a web page (the site) through Remotion's own Chrome. node shot.mjs <url> <out.png> <width> <height>
export const Shot: React.FC<{url: string}> = ({url}) => {
  const [h] = React.useState(() => delayRender('page'));
  return (
    <AbsoluteFill style={{background: '#0C0C0D'}}>
      <iframe src={url} style={{width: '100%', height: '100%', border: 0}} onLoad={() => setTimeout(() => continueRender(h), 2500)} />
    </AbsoluteFill>
  );
};
