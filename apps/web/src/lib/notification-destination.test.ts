import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { dictionaries } from './i18n';
import {
  NOTIFICATION_DESTINATIONS,
  NOTIFICATION_FALLBACK,
  notificationDestination,
  ruleKeyOfBodyKey,
} from './notification-destination';

/** Every route the shell has, read from the router rather than written down: a
 * destination that names a screen nobody built is the same defect as a rule with
 * no destination, one step further along. */
const ROUTES = new Set(
  readdirSync(fileURLToPath(new URL('../app/(app)/', import.meta.url)), {
    withFileTypes: true,
  })
    .filter((d) => d.isDirectory())
    .map((d) => d.name),
);

describe('notification destinations', () => {
  it('names a destination for every rule in the catalogue', () => {
    // The list comes from the Arabic catalogue, which is the one the product
    // ships. A rule added there and not here used to fall through to the alert
    // list silently, which reads on screen as "this is where that lives" when it
    // is only "nobody decided".
    const rules = Object.keys(dictionaries.ar)
      .filter((key) => key.startsWith('alerts.rule_'))
      .map((key) => key.slice('alerts.rule_'.length));
    expect(rules.length).toBeGreaterThan(20);
    const missing = rules.filter((rule) => !(rule in NOTIFICATION_DESTINATIONS));
    expect(missing).toEqual([]);
  });

  it('sends every destination to a screen that exists', () => {
    const targets = [...Object.values(NOTIFICATION_DESTINATIONS), NOTIFICATION_FALLBACK].filter(
      (href): href is string => href !== null,
    );
    expect(targets.length).toBeGreaterThan(0);
    for (const href of targets) {
      expect(href.startsWith('/')).toBe(true);
      expect(ROUTES.has(href.slice(1))).toBe(true);
    }
  });

  it('maps a delivered body key back to its rule', () => {
    expect(ruleKeyOfBodyKey('alerts.msg.low_stock')).toBe('low_stock');
    expect(notificationDestination('alerts.msg.low_stock')).toBe('/inventory');
    // The two backup conditions are one subsystem and one screen: the failure and
    // the overdue state must not send a reader to two different places.
    expect(notificationDestination('alerts.msg.backup_failed')).toBe('/system-health');
    expect(notificationDestination('alerts.msg.backup_overdue')).toBe('/system-health');
  });

  it('falls back to the alert list for a rule it has never seen', () => {
    // A deliberate answer, not an accident: the alert list always holds the alert
    // behind the notification. The test above is what stops this from being how a
    // real rule is handled.
    expect(notificationDestination('alerts.msg.something_new')).toBe(NOTIFICATION_FALLBACK);
    expect(NOTIFICATION_FALLBACK).toBe('/alerts');
  });
});
