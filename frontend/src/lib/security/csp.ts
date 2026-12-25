/**
 * The Content-Security-Policy every page is sent with (next.config.ts). It is a
 * static header, built once: a nonce would need every page rendered per request,
 * and Partial Prerendering cannot carry one (Next.js CSP guide). Without a nonce the
 * App Router's inline scripts (the page's RSC payload) need 'unsafe-inline': the
 * browser tests show `script-src 'self'` alone breaks every page, build-time SRI
 * hashes included. What the policy still stops: scripts, styles, fonts, images and
 * requests from any other host, plugins, framing, and <base> or form-target rewrites.
 */

export interface CspOptions {
  /** `next dev`: React's dev tooling evaluates code to rebuild server error stacks. */
  development: boolean;
}

export function contentSecurityPolicy({ development }: CspOptions): string {
  const directives: Record<string, string[]> = {
    "default-src": ["'self'"],
    "script-src": ["'self'", "'unsafe-inline'", ...(development ? ["'unsafe-eval'"] : [])],
    // The metrics page sizes its bars and ruler with style attributes. React escapes
    // all text and the app renders no user HTML, so this opens little.
    "style-src": ["'self'", "'unsafe-inline'"],
    // Icons are inline SVG; data: covers what a library may inline as an image.
    "img-src": ["'self'", "data:", "blob:"],
    // next/font serves the fonts from this origin.
    "font-src": ["'self'"],
    // The chat and the desk call only this server (Route Handlers, Server Actions).
    "connect-src": ["'self'"],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    "form-action": ["'self'"],
    "frame-ancestors": ["'none'"],
  };
  return Object.entries(directives)
    .map(([name, sources]) => `${name} ${sources.join(" ")}`)
    .join("; ");
}
