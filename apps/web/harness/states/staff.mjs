// The employee page's states.
//
// ONE STATE, AND IT EXISTS BECAUSE THE PAGE HAD NO ARM. /staff/[id] landed at 52a81c12 with eight
// sections and was never photographed: the page bundle had no entry for it, so no gate measured it
// and no frame existed. The state below is the population - a real record with a hire date, a day
// of sales, a drawer still open, a return, a cancellation, a paired phone and a timeline whose
// entries come from three different sources.
//
// WHAT IS DELIBERATELY EMPTY. The customer-side branches of the timeline are not wired in the
// backend yet (only the audit and invoice branches), and credit and store-credit cancellation is
// refused on purpose and pointed at the return flow. A section that renders empty because the
// branch is not wired is the honest rendering, and it is named in the report rather than cropped.
export const staffStates = {
  staffDetail: {
    page: 'staff-detail',
    router: '1',
    route: '/staff/3f9a1c22-7d64-4b18-9e30-5c8b2a6d4f71',
    id: '3f9a1c22-7d64-4b18-9e30-5c8b2a6d4f71',
    note: 'one employee, eight sections, one drawer still open and one paired phone',
    assert: `(() => {
      const text = document.body.textContent || '';
      const chips = Array.from(document.querySelectorAll('[data-tab-chip]'));
      return {
        ok: chips.some((chip) => (chip.getAttribute('data-tab-name') || '').includes('هالة')),
        chips: chips.length,
        salesShown: text.includes('INV-2026-004182'),
        drawerShown: text.includes('مفتوح') || text.includes('فتح'),
        returnShown: text.includes('RET-2026-000214'),
      };
    })()`,
  },
};
