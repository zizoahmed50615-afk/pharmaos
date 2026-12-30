/**
 * Server-supplied and shared-constant i18n keys (backlog B22).
 *
 * A `t(<expr>)` call whose argument carries no literal cannot be checked from
 * the call site, so it used to be verified by hand at every milestone. Each
 * such call site is declared here with the namespace it draws from.
 *
 * `apps/web/scripts/check-i18n.mjs` enforces both directions:
 *   - an undeclared opaque `t(...)` call fails the gate;
 *   - a declared namespace must still have keys in BOTH dictionaries, and a
 *     declaration whose call site disappeared fails as stale.
 *
 * Adding an entry is a statement about where the key comes from — it is not an
 * escape hatch from checking: the namespace itself is still verified.
 */
export type DynamicKeySource = {
  /** Path relative to apps/web/src. */
  file: string;
  /** The exact argument expression, whitespace-collapsed. */
  expr: string;
  /** Dictionary namespace the value is built in. */
  namespace: string;
};

export const DYNAMIC_KEY_SOURCES: DynamicKeySource[] = [
  // The privacy screens resolve a retention rule's basis and period through two functions that name
  // every code they know (basisKey) and compute the unit the decision was taken in (periodPhrase).
  // The basis resolver deliberately has NO fallback to the raw code: an unknown code reads as "a
  // basis this build does not describe" in both languages, and adding the sentence is the fix.
  {
    file: 'app/(app)/privacy/page.tsx',
    expr: 'basisKey(rule.basis)',
    namespace: 'privacy.basis',
  },
  // The privacy screens resolve an API value to a sentence through three exhaustive switches
  // (`fieldKey`, `purposeKey`, `channelKey`), so the call site carries no literal - and the switch
  // is the point: the API can send a channel this build has no words for, and a template would have
  // printed `privacy.channel.fax` in the middle of an Arabic sentence. Each switch names every
  // value it knows and answers a real sentence for the rest.
  {
    file: 'app/(app)/privacy/page.tsx',
    expr: 'fieldKey(field.field)',
    namespace: 'privacy.field',
  },
  // The preview's field state agrees with the field: «الملاحظات» is a feminine plural and takes
  // «غير مسجَّلة», and one string for every field said «غير مسجَّل» over it.
  {
    file: 'app/(app)/privacy/page.tsx',
    expr: 'fieldStateKey(field.field, field.present)',
    namespace: 'privacy.field',
  },
  {
    file: 'app/(app)/privacy/page.tsx',
    expr: 'purposeKey(consent.purpose)',
    namespace: 'privacy.purpose',
  },
  {
    file: 'app/(app)/privacy/page.tsx',
    expr: 'channelKey(value)',
    namespace: 'privacy.channel',
  },
  {
    file: 'app/(app)/privacy/page.tsx',
    expr: 'channelKey(consent.granted_via)',
    namespace: 'privacy.channel',
  },
  {
    file: 'app/(app)/privacy/page.tsx',
    expr: 'channelKey(request.channel)',
    namespace: 'privacy.channel',
  },
  // The setup screen's action paragraph. The key is chosen by `SETUP_ACTION_COPY`, a
  // `Record<ReadinessAction, string>` total over the API's own union, so the call site carries no
  // literal - and that is the point: when the server grew `repair_database`, this line printed the
  // raw key on the one check nobody had a frame of. The map makes the next server action a
  // typecheck failure until it has words; this declaration is what lets check:i18n verify that
  // every key in the map exists in both dictionaries.
  {
    file: 'app/(app)/setup/page.tsx',
    expr: 'SETUP_ACTION_COPY[check.action]',
    namespace: 'setup.action',
  },
  // The backup card names a job's state from the API's enum through a fixed table, so the call
  // site carries no literal. The table deliberately omits a status this build does not know
  // rather than printing it raw in the middle of an Arabic sentence, which is why the argument
  // cannot be a template literal: a template would resolve for every value the API can send.
  {
    file: 'app/(app)/system-health/page.tsx',
    expr: 'JOB_STATUS_KEY[data.last_job.status]!',
    namespace: 'health',
  },
  // The POS keyboard map: one string chosen by the state the cashier is in (oversell, pay dialog
  // open, drawer closed, empty cart, or the sale screen), so the call site carries no literal. It
  // is drawn twice - the pinned legend at sm and up, the «المفاتيح» sheet at 390 - and both read
  // this one variable, so the two widths cannot drift apart.
  {
    file: 'app/(app)/pos/page.tsx',
    expr: 'shortcutsKey',
    namespace: 'pos',
  },
  // The phone drawer and the strip name an open screen from the tab's own record: the title key is
  // chosen when the tab is opened (useTabs.openTab({ titleKey })), so the call site carries no
  // literal. The namespace is still checked in both dictionaries.
  //
  // The call site moved to components/tab-bar.tsx when one resolver took over naming a tab
  // (2026-12-22); the declaration follows the call, which is why it names the file.
  {
    file: 'components/tab-bar.tsx',
    expr: 'tab.titleKey',
    namespace: 'nav',
  },
  // The strip names a record by the KIND of record the route shows while the page is still
  // fetching, and goes back to it when the record is gone. The kind comes from the per-route
  // registration in lib/tab-titles.ts (TAB_TITLE_SOURCES), so the call site carries no literal -
  // and a path segment is deliberately not in that table, because the shell must never print an id.
  {
    file: 'components/tab-bar.tsx',
    expr: 'source.kindKey',
    namespace: 'tabs.kind',
  },
  // THE `t(key)` DECLARATION IS GONE WITH THE CALL (2026-12-23). The strip used to hand a `nav.*` key
  // from the navigation table straight to `t()`, which answers with the key itself when the dictionary
  // has no entry - so a renamed label would have put `nav.purchases_returns` on the strip in Latin. It
  // goes through `textForKey` now, which answers null and lets «شاشة» stand, and that call is not
  // opaque: the key still comes from the navigation table and `nav.*` is still declared above for
  // `tab.titleKey`.
  // The POS interaction row: the short claim is chosen by a helper in lib/ddi-claim.ts, so the key
  // carries no literal at the call site. The namespace is still verified in both dictionaries.
  //
  // It used to read `namespace: 'pos'`, which is a statement about a hundred and something keys
  // rather than about the six this helper can return: every pos.* key counted as reached, so the
  // dead-key rule could not see one of them. ddi-claim.ts returns pos.ddi_short_* and nothing else,
  // so the declaration says that.
  {
    file: 'app/(app)/pos/page.tsx',
    expr: 'ddiStatusShortKey(ddiResult.status, ddiResult.review_verified)',
    namespace: 'pos.ddi_short_',
  },
  // The stock row's reason sentence: which sentence a line gets is decided by the reason the
  // endpoint sent (expired, recalled, quarantined, held), so the call site carries no literal.
  // The `pos` namespace is still checked in both dictionaries, and the mapping itself is held
  // by a test in stock-issues.test.ts.
  {
    file: 'app/(app)/pos/page.tsx',
    expr: 'unusableKeys(stockIssue.entry.unusable.reason).sentence',
    namespace: 'pos',
  },
  // The row's tag: the same mapping, the short form of the same reason.
  {
    file: 'app/(app)/pos/page.tsx',
    expr: 'unusableKeys(stockIssue.entry.unusable.reason).chip',
    namespace: 'pos',
  },
  // The same two, in the card layout the screen draws below sm. Declared separately
  // because the declaration names the expression as written, and the card writes it
  // against `issue` rather than `stockIssue`: one expression, two call sites, and a
  // declaration that covered only the table is how the narrow layout went a night
  // without the sentence at all.
  {
    file: 'app/(app)/pos/page.tsx',
    expr: 'unusableKeys(issue.entry.unusable.reason).sentence',
    namespace: 'pos',
  },
  {
    file: 'app/(app)/pos/page.tsx',
    expr: 'unusableKeys(issue.entry.unusable.reason).chip',
    namespace: 'pos',
  },
  // Opening balances: the screen's copy for each state comes from
  // lib/opening-balance.ts, so the keys a state chooses between are named there and
  // the namespace here is still checked against both dictionaries.
  {
    file: 'app/(app)/inventory/opening/page.tsx',
    expr: 'copy.headlineKey',
    namespace: 'opening',
  },
  {
    file: 'app/(app)/inventory/opening/page.tsx',
    expr: 'copy.detailKey',
    namespace: 'opening',
  },
  {
    file: 'app/(app)/inventory/opening/page.tsx',
    expr: 'copy.approverKey',
    namespace: 'opening',
  },
  {
    file: 'app/(app)/inventory/opening/page.tsx',
    expr: 'copy.sideDetailKey',
    namespace: 'opening',
  },
  {
    file: 'app/(app)/inventory/opening/page.tsx',
    expr: 'copy.postedLabelKey',
    namespace: 'opening',
  },
  {
    file: 'app/(app)/inventory/opening/page.tsx',
    expr: 'copy.shortKey',
    namespace: 'opening',
  },
  {
    file: 'app/(app)/inventory/opening/page.tsx',
    expr: 'copy.claimLabelKey',
    namespace: 'opening',
  },
  // The summary draws the capital row's chip from the same state copy as the card.
  {
    file: 'app/(app)/inventory/opening/page.tsx',
    expr: 'capitalCopy.shortKey',
    namespace: 'opening',
  },
  // The two section headings are resolved where they are written: `t('opening.section_parties')` at
  // the call site, passed in as a string. One component draws both families, and the first version
  // handed it the KEY - a dynamic t() the dictionary could not check. A literal at the call site is
  // both checked and clearer, so the three declarations that used to sit here are gone.
  // identityBasisClaim returns one of pos.ddi_identity_reviewed / _machine /
  // _missing. The namespace is verified in both dictionaries by the gate, so a
  // claim can never point at a key that was renamed or never translated.
  {
    file: 'components/ddi-confirm-modal.tsx',
    expr: 'identityClaim.key',
    namespace: 'pos.ddi_identity_',
  },
  {
    file: 'app/(app)/devices/page.tsx',
    expr: 'stateKey(device.state)',
    namespace: 'devices.state.',
  },
  {
    file: 'app/(app)/notifications/page.tsx',
    expr: 'row.body_key',
    namespace: 'alerts.msg.',
  },
  {
    file: 'components/topbar.tsx',
    expr: 'row.body_key',
    namespace: 'alerts.msg.',
  },
  {
    file: 'components/topbar.tsx',
    expr: 'row.title_key',
    namespace: 'alerts.rule_',
  },
  // The dashboard draws his six blocks and their buttons from lib/home-tiles.ts,
  // so its two label calls are `home.` keys reached through a data field.
  {
    file: 'app/(app)/page.tsx',
    expr: 'tile.labelKey',
    namespace: 'home.',
  },
  {
    file: 'app/(app)/page.tsx',
    expr: 'block.labelKey',
    namespace: 'home.',
  },
  // A tab's label is the navigation label of the screen it holds, or '' when
  // the route has none (the strip then shows the path, never a raw key).
  // The top bar's menus draw their labels from the navigation definition, the
  // same source the sidebar and the tab strip draw from (plan item 7).
  {
    file: 'components/command-palette.tsx',
    expr: 'group.labelKey',
    namespace: 'palette.kind.',
  },
  {
    file: 'components/icon-rail.tsx',
    expr: 'item.labelKey',
    namespace: 'nav.',
  },
  {
    file: 'components/top-menus.tsx',
    expr: 'item.labelKey',
    namespace: 'nav.',
  },
  {
    file: 'components/top-menus.tsx',
    expr: 'menu.labelKey',
    namespace: 'nav.group.',
  },
  {
    file: 'components/tab-bar.tsx',
    expr: 'tab.titleKey',
    namespace: 'nav.',
  },
  {
    file: 'app/(app)/shortages/page.tsx',
    expr: 's.reason_key',
    namespace: 'shortages.substitute_reason_',
  },
  {
    file: 'app/login/page.tsx',
    expr: 'errors.username.message',
    namespace: 'login.',
  },
  {
    file: 'app/login/page.tsx',
    expr: 'errors.password.message',
    namespace: 'login.',
  },
  {
    file: 'components/medication-editor.tsx',
    expr: 'lvlErr',
    namespace: 'catalog.err_',
  },
  // The first-run wizard turns an API error code into the sentence the
  // pharmacist reads, exactly like formatApiErrorMessage does, so the code
  // arrives as a variable and the namespace is the whole error registry.
  { file: 'app/(app)/setup/page.tsx', expr: 'key', namespace: 'errors.' },
  // The POS interaction panel and the medication editor render a claim about
  // review from the server's review state (M0). Each function returns one key
  // from a fixed set in the DDI namespaces, so the namespace is declared here
  // and the keys themselves are still checked by the parity rule.
  {
    file: 'app/(app)/pos/page.tsx',
    expr: 'ddiStatusClaim(ddiResult.status, ddiResult.review_verified).key',
    namespace: 'pos.ddi_',
  },
  {
    file: 'app/(app)/pos/page.tsx',
    expr: 'ddiAlertsLabelKey(ddiResult.review_verified)',
    namespace: 'pos.ddi_alerts',
  },
  {
    file: 'app/(app)/pos/page.tsx',
    expr: 'ddiReviewBasisKey(ddiResult.review_basis)',
    namespace: 'pos.ddi_review_basis_',
  },
  {
    file: 'components/medication-editor.tsx',
    expr: 'claim.key',
    namespace: 'catalog.ddi_ingredients_',
  },
  // The audit trail. Three of its labels are chosen at run time: the operation a
  // stored code names, the family a code belongs to, and the name of a metadata
  // key in the evidence block. Each set is a registry of dictionary keys in
  // lib/audit-labels.ts, so the namespace is declared here and the parity rule
  // still checks both dictionaries key by key.
  { file: 'app/(app)/audit/page.tsx', expr: 'actionKey', namespace: 'audit.action.' },
  { file: 'app/(app)/audit/page.tsx', expr: 'familyLabelKey(key)', namespace: 'audit.family.' },
  {
    file: 'app/(app)/audit/page.tsx',
    expr: 'familyLabelKey(row.family)',
    namespace: 'audit.family.',
  },
  // The details block's label: the product's own name for a metadata key, or the generic
  // «بيان إضافي» when the product has no name for it. Both are `audit.meta.*` keys - the
  // generic one is META_UNKNOWN_LABEL_KEY - so the namespace is the same and the fallback is
  // inside it rather than a literal beside the call site.
  {
    file: 'app/(app)/audit/page.tsx',
    expr: 'labelKey',
    namespace: 'audit.meta.',
  },
  // The same block, for a key the product has never named: the generic label is a key of its
  // own (META_UNKNOWN_LABEL_KEY = audit.meta.unknown), so it is declared rather than written as
  // a literal beside the call site - a literal there would be a second place to keep in step.
  {
    file: 'app/(app)/audit/page.tsx',
    expr: 'labelKey ?? META_UNKNOWN_LABEL_KEY',
    namespace: 'audit.meta.',
  },
  { file: 'app/(app)/audit/page.tsx', expr: 'key', namespace: 'audit.chain_problem_' },
  // The audit screen names a row's family through a table keyed by the API's own family value, so the
  // call site carries no literal. The table's values are `audit.family.*` keys and its fallback is
  // `audit.family.other`, so the namespace is the one the table draws from - and the namespace is still
  // checked in both dictionaries.
  {
    file: 'app/(app)/audit/page.tsx',
    expr: 'familyLabelKey(family)',
    namespace: 'audit',
  },
  // The shell's inert section: a section that has no screens yet takes its label from the nav entry it
  // was given, and every nav label is a `nav.*` key from src/lib/nav-groups.ts. Passing the key as a
  // prop is why the call site has no literal; the namespace check is what keeps a `settings.*` key from
  // arriving here unnoticed.
  {
    file: 'components/top-menus.tsx',
    expr: 'labelKey',
    namespace: 'nav',
  },
  // The environment row: `production` / `staging` / `development` from the API, through a fixed table.
  // An unknown value is printed as it arrives rather than omitted, so the argument cannot be a template.
  {
    file: 'app/(app)/system-health/page.tsx',
    expr: 'ENVIRONMENT_KEY[data.app.environment]!',
    namespace: 'health',
  },
  // The employee page's payment column. The API answers `cash` / `card` / `credit` and the screen
  // prints the dictionary's word for it; the map is total over the three the API can send, and an
  // unknown value falls back to the token rather than to a blank.
];
