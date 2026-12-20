'use client';

import { useParams } from 'next/navigation';

import { DesignStageView } from '../stage-view';

export default function DesignStage() {
  const params = useParams<{ theme: string }>();
  return <DesignStageView theme={params?.theme === 'dark' ? 'dark' : 'light'} />;
}
