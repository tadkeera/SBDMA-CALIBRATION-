/** @type {import('next').NextConfig} */

/**
 * The browser talks to `/api/v1/*` on its own origin and Next rewrites that to
 * the FastAPI server. Consequences:
 *  - the session cookie is same-site, so `SameSite=Strict` actually holds;
 *  - no CORS preflight on every request;
 *  - the client never needs to know the backend host, which keeps the sandbox
 *    preview and the production deployment on the same code path.
 */
const API_ORIGIN = process.env.API_ORIGIN ?? 'http://127.0.0.1:8000';

/**
 * The version the interface prints, read from the repository's single source of truth.
 *
 * `VERSION` at the root is what the release bump moves, and the backend's health endpoint
 * and the k8s image tags are checked against it by `tests/test_infra_wiring.py`. The footer
 * used to hold its own literal and announced 2.5.0 to the running system two releases after
 * the file said otherwise. Reading the same file here — at build time, inlined by Next —
 * means the browser can no longer disagree with the API about which release is deployed.
 */
const APP_VERSION = require('fs')
  .readFileSync(require('path').join(__dirname, 'VERSION'), 'utf8')
  .trim();

const nextConfig = {
  reactStrictMode: true,
  outputFileTracingRoot: __dirname,
  poweredByHeader: false,
  env: { NEXT_PUBLIC_APP_VERSION: APP_VERSION },
  async rewrites() {
    return [
      {
        source: '/api/v1/:path*',
        destination: `${API_ORIGIN}/api/v1/:path*`,
      },
    ];
  },
  async headers() {
    return [
      {
        source: '/(.*)',
        headers: [
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'X-Frame-Options', value: 'SAMEORIGIN' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
          { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=()' },
        ],
      },
    ];
  },
};

module.exports = nextConfig;
