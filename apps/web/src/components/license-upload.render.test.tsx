/**
 * A refused licence upload has to leave something on the screen.
 *
 * The defect this pins: the sentence under the upload control was derived from `readFailure(details)`,
 * so an error the API did not classify in `details` produced no sentence and the paragraph was not
 * rendered at all. The only report was a toast that clears after three seconds (lib/toast-store.ts),
 * which left the one screen where a pharmacist learns their licence file is wrong looking as though
 * nothing had happened. The toast is the announcement; the paragraph is the record.
 */

import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { ApiRequestError, type FailureFacts } from '@/lib/api';
import { setI18nLocale, t } from '@/lib/i18n';

import { LicenseRefusal, refusalSentence } from './license-upload';

describe('a refused licence upload leaves a record', () => {
  it('has words for an error the API did not classify in details', () => {
    setI18nLocale('ar');
    // The case that rendered nothing: not an ApiRequestError at all, so readFailure has nothing to read.
    const sentence = refusalSentence(new Error('boom'));
    expect(sentence.trim()).not.toBe('');
    expect(sentence).not.toMatch(/^errors\./);
  });

  it('has words for a classified error too, and takes the class sentence', () => {
    setI18nLocale('ar');
    const error = new ApiRequestError('E-LIC-001', 'refused', {
      failure_class: 'credential',
      incident_id: 'INC-42',
    });
    expect(refusalSentence(error)).toBe(t('settings.software_license.fail_credential'));
  });

  it('renders the paragraph for a refusal that carries no facts', () => {
    setI18nLocale('ar');
    const sentence = t('settings.software_license.fail_credential');
    const markup = renderToStaticMarkup(<LicenseRefusal refusal={sentence} failure={null} />);
    expect(markup).toContain('role="alert"');
    expect(markup).toContain(sentence);
  });

  it('renders the paragraph for facts that carry no sentence, and adds the incident line', () => {
    setI18nLocale('ar');
    const facts: FailureFacts = { failureClass: 'credential', incidentId: 'INC-42' };
    const markup = renderToStaticMarkup(<LicenseRefusal refusal={null} failure={facts} />);
    expect(markup).toContain('role="alert"');
    expect(markup).toContain(t('settings.software_license.fail_credential'));
    expect(markup).toContain('INC-42');
    expect(markup).toContain('dir="ltr"');
  });

  it('renders nothing before an attempt', () => {
    setI18nLocale('ar');
    expect(renderToStaticMarkup(<LicenseRefusal refusal={null} failure={null} />)).toBe('');
  });
});
