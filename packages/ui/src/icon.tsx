'use client';

import {
  Activity,
  BadgeCheck,
  BadgeInfo,
  Banknote,
  Bell,
  BookOpen,
  CheckCircle2,
  CircleAlert,
  Info,
  CalendarCheck,
  ClipboardList,
  CreditCard,
  Eye,
  EyeOff,
  FileText,
  Flag,
  Funnel,
  LayoutDashboard,
  LayoutGrid,
  List,
  LogOut,
  type LucideIcon,
  Package,
  Plus,
  Receipt,
  RotateCcw,
  Search,
  Settings,
  ShieldCheck,
  ShoppingBag,
  ShoppingCart,
  Smartphone,
  ChartColumn,
  ChartPie,
  HandCoins,
  KeyRound,
  Key,
  LifeBuoy,
  DatabaseBackup,
  Percent,
  Siren,
  Store,
  TrendingUp,
  Wrench,
  TriangleAlert,
  UserRound,
  RotateCw,
  ALargeSmall,
  X,
  Users,
  ChevronDown,
  ChevronUp,
  ChevronsUpDown,
} from 'lucide-react';
import * as React from 'react';

import { cn } from './cn';

/**
 * Thin wrapper over lucide-react so pages never import the library directly —
 * one place to pin sizing/stroke behavior and one swap point if the icon
 * stack ever changes. Icons are stroke-based glyphs (lucide is MIT); arrows
 * that carry direction meaning must be flipped by callers via
 * `rtl:-scale-x-100` — the glyphs themselves stay direction-neutral here.
 */

export const ICONS = {
  dashboard: LayoutDashboard,
  pos: ShoppingCart,
  catalog: BookOpen,
  // /catalog/trust is not a second catalogue: it is the screen where a price is
  // trusted. Two routes, two identities - a glyph that means two things means
  // neither, and the tab strip is where that becomes unreadable.
  catalog_trust: BadgeCheck,
  inventory: Package,
  stocktake: ClipboardList,
  shortages: TriangleAlert,
  purchases: ShoppingBag,
  customers: Users,
  returns: RotateCcw,
  prescriptions: FileText,
  finance: CreditCard,
  // Money owed to us, as opposed to money moved: a hand and coins, not a card.
  receivables: HandCoins,
  compliance: ShieldCheck,
  cashier: Receipt,
  // A till session is the drawer, not the receipt it prints.
  tills: Banknote,
  alerts: Siren,
  notifications: Bell,
  reports: ChartPie,
  users: UserRound,
  // A role is what a person may do, not a second list of people.
  roles: KeyRound,
  settings: Settings,
  // A branch is a place; first-run setup is a tool. Neither is a settings gear.
  branches: Store,
  setup: Wrench,
  devices: Smartphone,
  // Wave 1 §5: the operational health screen has its own glyph so the owner
  // can find "is my system healthy?" without reading the menu twice.
  health: Activity,
  about: BadgeInfo,
  logout: LogOut,
  bell: Bell,
  tone_success: CheckCircle2,
  tone_error: CircleAlert,
  tone_info: Info,
  calendar: CalendarCheck,
  // His shell draws a "+", a launcher grid, a list, a trend arrow and a flag in
  // the icon rail (mock-up of 16 Dec). The glyphs live here with the rest so
  // pages still never import lucide directly.
  plus: Plus,
  apps: LayoutGrid,
  list: List,
  trend: TrendingUp,
  // A column chart, added because TrendingUp at 14px in an Arabic row reads as
  // two Arabic letters rather than an icon - the best-sellers tile was read as
  // "هم الأصناف...". Columns cannot be mistaken for text.
  chart: ChartColumn,
  flag: Flag,
  eye: Eye,
  search: Search,
  // A COLUMN'S OWN FILTER. The catalogue's sheet gives every column a filter, and the glyph says
  // "this narrows the column" rather than "search the screen" - which is what the magnifier beside
  // it already means.
  filter: Funnel,
  eye_off: EyeOff,
  refresh: RotateCw,
  text_size: ALargeSmall,
  // The strip's controls share one size and one stroke because they sit beside each other: the +
  // and the chip's close are the same weight of mark, so the least-used control does not out-shout
  // the tabs. A typed character could never guarantee that - it has no stroke, only a font.
  close: X,
  // A trigger's resting affordance: it says "this opens something" before anything is open.
  chevron_down: ChevronDown,
  // The three states of a sortable column heading: this column is ordered up, it
  // is ordered down, or it is not the ordered one. They are one family on
  // purpose - a heading that swaps between two glyph families reads as two
  // different controls as the reader clicks down a table.
  chevron_up: ChevronUp,
  chevron_sort: ChevronsUpDown,
  // THE SETTINGS PAGE'S OWN GROUPS. Four glyphs added because the page grouped itself and each
  // group has to be findable without reading its heading: a percent sign for the tax identity, a
  // cylinder-and-arrow for the backup, a key for the licence that belongs to the machine, and a
  // ring for the support call. None of them is a route glyph borrowed for a second meaning -
  // `roles` keeps KeyRound because a role is what a person may do, and the licence key is a
  // different key.
  tax: Percent,
  backup: DatabaseBackup,
  licence: Key,
  support: LifeBuoy,
} as const;

export type IconName = keyof typeof ICONS;

/**
 * Icons that point along the reading direction. These mirror in RTL; the rest -
 * a printer, a pill, a barcode, a clock, a cart - must not, because they are
 * objects rather than directions.
 *
 * Getting this wrong is invisible in Latin and wrong in Arabic: a chevron that
 * points "next" in an LTR mock points "back" once the layout flips. Naming them
 * here means a screen cannot decide for itself, which is the same rule as the
 * icon slot.
 */
export const DIRECTIONAL_ICONS: ReadonlySet<IconName> = new Set<IconName>([
  // Only what genuinely points along the reading direction. In this set that is
  // the sign-out glyph, whose arrow leaves the door on a side: in Arabic the
  // door is on the other side. The trend arrow and the returns circle are
  // objects, not directions, and mirroring them would be wrong - the same
  // distinction as a printer versus a chevron.
  'logout',
]);

export function Icon({
  name,
  className,
  size = 16,
  strokeWidth = 2,
}: {
  name: IconName;
  className?: string;
  size?: number;
  strokeWidth?: number;
}) {
  const Glyph = ICONS[name] as LucideIcon;
  return (
    <Glyph
      size={size}
      strokeWidth={strokeWidth}
      className={cn('shrink-0', DIRECTIONAL_ICONS.has(name) && 'rtl:-scale-x-100', className)}
      aria-hidden
    />
  );
}
