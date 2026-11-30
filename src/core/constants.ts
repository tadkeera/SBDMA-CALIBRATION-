export const DEV_CREDIT_AR = 'تطوير: تذكرة للحلول البرمجية والأنظمة';
export const DEV_CREDIT_EN = 'Developed by Tadkrah Software Solutions & Systems';
export const DEV_CREDIT_URL = 'https://link.gettap.co/tadkrah';

/**
 * The release the screen is showing — and it is read from the build, not typed here.
 *
 * It used to be a literal (`'2.5.0'`), and that literal was the one place the version bump
 * missed: `VERSION`, `package.json`, the backend's ``app_version`` and both k8s manifests
 * were raised to 2.5.1 while the footer kept announcing 2.5.0 to everyone looking at the
 * running system. A number written twice is a number that will disagree with itself.
 *
 * ``next.config.js`` inlines ``NEXT_PUBLIC_APP_VERSION`` from the repository's ``VERSION``
 * file, so the footer, the health endpoint and the tag cannot drift apart: they are all the
 * same string, and a release that moves the file moves all three.
 */
export const APP_VERSION = process.env.NEXT_PUBLIC_APP_VERSION ?? '0.0.0-unknown';

export const ORG_AR = 'الهيئة العليا للأدوية والمستحضرات الطبية';
export const ORG_EN = 'Supreme Board of Drugs & Medical Devices (SBDMA)';
