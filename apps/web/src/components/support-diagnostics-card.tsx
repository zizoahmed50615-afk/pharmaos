'use client';

import { Button, Card, CardContent, CardHeader, CardTitle } from '@pharmaos/ui';
import { useEffect, useState } from 'react';

import { useAuth } from '@/lib/auth-store';
import { t } from '@/lib/i18n';

type ExportResult = 'saved' | 'owner_session_required' | 'failed';
type ExportDiagnostics = () => Promise<ExportResult>;

export function SupportDiagnosticsCard() {
  const isOwner = useAuth((s) => s.user?.role === 'super_admin');
  const [bridge, setBridge] = useState<ExportDiagnostics>();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ExportResult>();
  useEffect(() => {
    const desktop = (window as Window & { pharmaos?: { exportDiagnostics?: ExportDiagnostics } })
      .pharmaos;
    if (desktop?.exportDiagnostics) setBridge(() => desktop.exportDiagnostics);
  }, []);
  if (!isOwner || !bridge) return null;

  const exportFile = async () => {
    setBusy(true);
    setResult(undefined);
    try {
      setResult(await bridge());
    } catch {
      setResult('failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{t('settings.diagnostics.title')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p className="text-ink-muted">{t('settings.diagnostics.hint')}</p>
        <Button type="button" variant="outline" disabled={busy} onClick={() => void exportFile()}>
          {busy ? t('settings.diagnostics.saving') : t('settings.diagnostics.save')}
        </Button>
        {result && <p role="status">{t(`settings.diagnostics.${result}`)}</p>}
      </CardContent>
    </Card>
  );
}
