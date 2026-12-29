// The customer record's states.
//
// ONE STATE, AND IT EXISTS BECAUSE A GATE HAD NO SUBJECT. The composition gate in render.mjs compares
// every tab's joined label against the record's own display name on every frame it shoots - and for a
// whole round there was no frame with a record name in a tab to compare. The entry arm for this page
// (`customers-detail`) was added with a comment saying "without this arm there was no frame of it at
// all", and nothing invoked it: no state named it, so `0 mismatched` was a statement about an empty
// population. This state is the population.
//
// The name is the longest one in the fixtures, so the frame is also the one where the label is cut -
// the middle ellipsised, the family name kept - which is the composition the gate is about.
export const customerStates = {
  // A RECORD WITH BOTH IDENTIFIERS AND TWO CLINICAL FLAGS. The state above proves the empty
  // answer; this one proves the populated one and the mask that now distinguishes a 14-digit
  // national ID from a shorter insurance number. Same page, same tab, different customer.
  CtabRecordIdentified: {
    page: 'customers-detail',
    router: '1',
    route: '/customers/4a7c2e19-8b31-4d55-9e21-0f3a6c7d8e9b',
    id: '4a7c2e19-8b31-4d55-9e21-0f3a6c7d8e9b',
    query: 'tabs=record',
    note: 'one customer with both identifiers on file and one allergy and one condition: the populated health state and the distinguishable mask',
    assert: `(() => {
      const chips = Array.from(document.querySelectorAll('[data-tab-chip]'));
      const named = chips.filter((chip) => (chip.getAttribute('data-tab-name') || '').includes('سلمى'));
      const text = document.body.textContent || '';
      return {
        ok: named.length === 1 && text.includes('بنسلين') && text.includes('سكري'),
        chips: chips.length,
        named: named.length,
        allergyShown: text.includes('بنسلين'),
        conditionShown: text.includes('سكري'),
      };
    })()`,
  },
  CtabRecord: {
    page: 'customers-detail',
    router: '1',
    route: '/customers/9c1e7a52-3b4d-4f60-8e21-5d6a7b8c9d0e',
    id: '9c1e7a52-3b4d-4f60-8e21-5d6a7b8c9d0e',
    query: 'tabs=record',
    note: 'one customer record, open in its own tab, named by the page: the frame the composition gate needs',
    assert: `(() => {
      const name = 'أحمد محمد عبد الرحمن عبد الله السيد الششتاوي';
      const chips = Array.from(document.querySelectorAll('[data-tab-chip]'));
      const named = chips.filter((chip) => (chip.getAttribute('data-tab-name') || '').trim() === name);
      const label = named[0] ? named[0].querySelector('[data-tab-label]') : null;
      const shown = label ? (label.textContent || '').replace(/\\u00a0/g, ' ').replace(/\\s+/g, ' ').trim() : '';
      const heading = Array.from(document.querySelectorAll('h1, h2')).some((n) => (n.textContent || '').includes('منى') || (n.textContent || '').includes('أحمد'));
      return {
        ok: named.length === 1 && shown === name,
        chips: chips.length,
        named: named.length,
        shown,
        heading,
      };
    })()`,
  },
};
