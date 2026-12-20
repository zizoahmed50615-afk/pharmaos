import { notFound } from 'next/navigation';

/**
 * The design page is a tool, not a feature: it lists every token and every
 * primitive, which is exactly what a paying pharmacy should never be able to
 * open in its own browser. It exists in development and is not routable in a
 * production build - `next build` sets NODE_ENV to production, so the page
 * answers 404 there without any extra configuration.
 */
export default function DesignLayout({ children }: { children: React.ReactNode }) {
  if (process.env.NODE_ENV === 'production') notFound();
  return <>{children}</>;
}
