import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { DataTable, type DataTableColumn } from './data-table';

interface Row {
  id: string;
  name: string;
  price: string;
}

const columns: DataTableColumn<Row>[] = [
  { key: 'name', header: 'الاسم', cell: (row) => row.name, width: 'w-2/3' },
  { key: 'price', header: 'السعر', cell: (row) => row.price, width: 'w-16', align: 'end' },
  { key: 'stock', header: 'المتوفر', cell: () => '—', hideOnPhone: true },
];

const rows: Row[] = [
  { id: 'a', name: 'بانادول 500 مجم 20 قرص', price: '12.50' },
  { id: 'b', name: 'اسم طويل جدا لصنف يحتاج إلى أكثر من سطر في عمود ضيق', price: '9.00' },
];

describe('DataTable', () => {
  it('table.renders-a-header-cell-per-column-and-a-row-per-record', () => {
    const { container } = render(
      <DataTable columns={columns} rows={rows} rowKey={(row) => row.id} />,
    );
    const html = container.innerHTML;
    expect(html.match(/<th /g)?.length).toBe(3);
    expect(html.match(/<tr/g)?.length).toBe(3); // header + two rows
  });

  it('table.a-row-is-never-height-capped-so-its-content-can-wrap', () => {
    const { container } = render(
      <DataTable columns={columns} rows={rows} rowKey={(row) => row.id} />,
    );
    const html = container.innerHTML;
    // The defect this primitive exists for: a row that cannot grow. No fixed
    // height, and the cell is allowed to break a long word.
    expect(html).not.toMatch(/\bh-\d/);
    expect(html).not.toContain('truncate');
    expect(html).toContain('break-words');
    // One deliberate exception, narrowed here rather than the rule dropped: a FIGURE cell is
    // nowrap below sm, because a price is atomic and its column is sized by it. Every text cell
    // still wraps - which is the property this test exists for.
    for (const cell of Array.from(container.querySelectorAll('td'))) {
      const isFigure = cell.className.includes('tabular-nums');
      if (isFigure) continue;
      expect(cell.className, `a text cell that cannot wrap: ${cell.textContent}`).not.toContain(
        'whitespace-nowrap',
      );
    }
  });

  it('table.phone-hidden-columns-are-hidden-on-both-the-head-and-the-body', () => {
    const { container } = render(
      <DataTable columns={columns} rows={rows} rowKey={(row) => row.id} />,
    );
    const html = container.innerHTML;
    // Two places to forget: a header without its cells, or cells without their
    // header, both leave a column of values with no label above it.
    expect(html.match(/max-sm:hidden/g)?.length).toBe(3); // 1 header + 2 cells
  });

  it('table.a-number-column-aligns-to-the-inline-end', () => {
    const { container } = render(
      <DataTable columns={columns} rows={rows} rowKey={(row) => row.id} />,
    );
    const html = container.innerHTML;
    expect(html).toContain('text-end');
  });

  it('table.the-header-stays-when-the-rows-scroll', () => {
    const { container } = render(
      <DataTable columns={columns} rows={rows} rowKey={(row) => row.id} />,
    );
    // Sticky is a class, not a behaviour a still can prove - but a header cell that
    // is not sticky cannot be proved either, and this is the half that can fail in a
    // build. The surface behind it is what stops rows showing through.
    for (const th of Array.from(container.querySelectorAll('th'))) {
      expect(th.className, 'a header cell that scrolls away is a column with no label').toContain(
        'sticky',
      );
      // The band's ground is a token, not a fixed utility: light and dark need different values,
      // and the dark one exists because --surface and the panel are the same colour there.
      expect(th.className).toContain('bg-[var(--table-head-bg)]');
    }
  });

  it('table.a-number-column-uses-tabular-figures', () => {
    const { container } = render(
      <DataTable columns={columns} rows={rows} rowKey={(row) => row.id} />,
    );
    const cells = Array.from(container.querySelectorAll('tbody tr:first-child td'));
    // `noUncheckedIndexedAccess` is on: an index read is `T | undefined`, so the cell the test is
    // about is asserted once here rather than at every use below.
    const price = cells[1]!;
    const name = cells[0]!;
    expect(price.className).toContain('tabular-nums');
    expect(name.className).not.toContain('tabular-nums');
  });

  it('table.a-still-row-takes-no-tab-stop', () => {
    const { container } = render(
      <DataTable columns={columns} rows={rows} rowKey={(row) => row.id} />,
    );
    for (const row of Array.from(container.querySelectorAll('tbody tr'))) {
      expect(row.getAttribute('tabindex')).toBeNull();
      expect(row.getAttribute('role')).toBeNull();
    }
  });

  it('table.an-activatable-row-takes-focus-and-answers-enter-and-space', () => {
    const activated: string[] = [];
    const { container } = render(
      <DataTable
        columns={columns}
        rows={rows}
        rowKey={(row) => row.id}
        onRowActivate={(row) => activated.push(row.id)}
        rowLabel={(row) => `افتح ${row.name}`}
      />,
    );
    const first = container.querySelector('tbody tr') as HTMLElement;
    expect(first!.getAttribute('tabindex')).toBe('0');
    expect(first!.getAttribute('role')).toBe('button');
    expect(first!.getAttribute('aria-label')).toBe(`افتح ${rows[0]!.name}`);
    fireEvent.keyDown(first!, { key: 'Enter' });
    fireEvent.keyDown(first!, { key: ' ' });
    fireEvent.click(first);
    expect(activated).toEqual(['a', 'a', 'a']);
  });

  it('table.the-header-carries-a-shadow-only-when-the-body-has-scrolled', () => {
    // The cut row under a pinned header reads as damage; the shadow is what turns the edge into
    // "there is more above". Absent at scroll zero, present once scrolled - asserted, because a
    // shadow that is always on is decoration and one that never appears is a defect.
    const { container } = render(
      <div style={{ maxHeight: 120, overflowY: 'auto' }}>
        <DataTable columns={columns} rows={rows} rowKey={(row) => row.id} />
      </div>,
    );
    const table = container.querySelector('table') as HTMLElement;
    expect(table.getAttribute('data-scrolled')).toBe('false');
    expect(container.innerHTML).not.toContain('sticky-shadow-from');
    const scroller = container.firstElementChild as HTMLElement;
    Object.defineProperty(scroller, 'scrollTop', { value: 40, writable: true });
    fireEvent.scroll(scroller);
    expect(table.getAttribute('data-scrolled')).toBe('true');
    expect(container.innerHTML).toContain('sticky-shadow-from');
    Object.defineProperty(scroller, 'scrollTop', { value: 0, writable: true });
    fireEvent.scroll(scroller);
    expect(table.getAttribute('data-scrolled')).toBe('false');
  });

  it('table.the-caption-is-available-to-a-screen-reader-and-not-on-screen', () => {
    const { container } = render(
      <DataTable columns={columns} rows={rows} rowKey={(row) => row.id} caption="الأصناف" />,
    );
    const caption = container.querySelector('caption');
    expect(caption?.textContent).toBe('الأصناف');
    expect(caption?.className).toContain('sr-only');
  });

  describe('cardOnPhone', () => {
    const withCards = (
      <DataTable
        columns={columns}
        rows={rows}
        rowKey={(row) => row.id}
        cardOnPhone={{ titleKey: 'name' }}
      />
    );

    it('table.card-on-phone-renders-cards-not-a-squeezed-table', () => {
      const original = window.matchMedia;
      window.matchMedia = ((query: string) => ({
        matches: query.includes('639'),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      })) as unknown as typeof window.matchMedia;
      try {
        const { container } = render(withCards);
        expect(container.querySelector('[data-card-on-phone]')).not.toBeNull();
        expect(container.querySelector('table')).toBeNull();
        // Every fact the table would show is still on the card, as a label and a value.
        expect(container.textContent).toContain(rows[0]!.name);
        expect(container.textContent).toContain('السعر');
      } finally {
        window.matchMedia = original;
      }
    });

    it('table.card-on-phone-leaves-the-table-alone-above-the-breakpoint', () => {
      const original = window.matchMedia;
      window.matchMedia = ((query: string) => ({
        matches: false,
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      })) as unknown as typeof window.matchMedia;
      try {
        const { container } = render(withCards);
        expect(container.querySelector('table')).not.toBeNull();
        expect(container.querySelector('[data-card-on-phone]')).toBeNull();
      } finally {
        window.matchMedia = original;
      }
    });

    it('table.a-hidden-on-phone-column-is-not-on-the-card-either', () => {
      const original = window.matchMedia;
      window.matchMedia = ((query: string) => ({
        matches: query.includes('639'),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      })) as unknown as typeof window.matchMedia;
      try {
        const { container } = render(withCards);
        // `stock` is hideOnPhone, so neither arrangement shows it - the card is not a place where
        // a column the table hides quietly reappears.
        expect(container.textContent).not.toContain('المتوفر');
      } finally {
        window.matchMedia = original;
      }
    });

    const phone = () => {
      const original = window.matchMedia;
      window.matchMedia = ((query: string) => ({
        matches: query.includes('639'),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      })) as unknown as typeof window.matchMedia;
      return () => {
        window.matchMedia = original;
      };
    };

    it('table.card-chips-and-meta-are-placed-without-their-labels', () => {
      const restore = phone();
      try {
        const { container } = render(
          <DataTable
            columns={[
              { key: 'name', header: 'الاسم', cell: (row) => row.name },
              { key: 'role', header: 'الدور', cell: () => 'كاشير' },
              { key: 'status', header: 'الحالة', cell: () => 'نشط' },
              { key: 'seen', header: 'آخر دخول', cell: () => 'اليوم 1:54 م' },
            ]}
            rows={rows}
            rowKey={(row) => row.id}
            cardOnPhone={{
              titleKey: 'name',
              chipKeys: ['role', 'status'],
              metaKeys: ['seen'],
            }}
          />,
        );
        // The values are on the card, their headings are not: a card states the person's role and
        // status as chips, not as two more label/value pairs to read across.
        expect(container.textContent).toContain('كاشير');
        expect(container.textContent).toContain('نشط');
        expect(container.textContent).toContain('اليوم 1:54 م');
        expect(container.textContent).not.toContain('الدور');
        expect(container.textContent).not.toContain('الحالة');
        expect(container.querySelector('dl')).toBeNull();
      } finally {
        restore();
      }
    });

    it('table.a-card-only-column-is-never-in-the-table', () => {
      const restore = phone();
      const cardColumns: DataTableColumn<Row>[] = [
        ...columns,
        { key: 'card_actions', header: 'الإجراءات', cardOnly: true, cell: () => 'قائمة' },
      ];
      try {
        const { container } = render(
          <DataTable
            columns={cardColumns}
            rows={rows}
            rowKey={(row) => row.id}
            cardOnPhone={{ titleKey: 'name', actionsKey: 'card_actions' }}
          />,
        );
        expect(container.textContent).toContain('قائمة');
      } finally {
        restore();
      }
      // And above the breakpoint it is not a column: the table would otherwise grow a heading for
      // a control it does not have.
      const { container } = render(
        <DataTable
          columns={cardColumns}
          rows={rows}
          rowKey={(row) => row.id}
          cardOnPhone={{ titleKey: 'name', actionsKey: 'card_actions' }}
        />,
      );
      expect(container.textContent).not.toContain('قائمة');
      expect(container.innerHTML.match(/<th /g)?.length).toBe(3);
    });

    it('table.a-column-the-card-does-not-place-is-still-shown-with-its-label', () => {
      const restore = phone();
      try {
        const { container } = render(
          <DataTable
            columns={[
              { key: 'name', header: 'الاسم', cell: (row) => row.name },
              { key: 'price', header: 'السعر', cell: (row) => row.price },
            ]}
            rows={rows}
            rowKey={(row) => row.id}
            cardOnPhone={{ titleKey: 'name' }}
          />,
        );
        // A card arrangement that quietly drops a fact is the same defect as a squeezed table:
        // the reader cannot tell what they were not shown.
        expect(container.textContent).toContain('السعر');
        expect(container.textContent).toContain(rows[0]!.price);
      } finally {
        restore();
      }
    });
  });
});
