import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * Hotfix 2.5.2, defect 3.
 *
 * `/reference-manual` was linked from the test-execution page and answered 404. Nothing
 * in the build noticed: Next.js resolves a `Link` to a path that does not exist at
 * runtime, so a dead internal link is a type-correct, lint-clean, silently broken page.
 *
 * This test walks every internal target it can find — `href="…"`, `` href={`…`} ``,
 * `router.push('…')` and the `href:` entries of the navigation registry — and requires
 * each one to resolve to a `page.tsx` under `src/app`. A dynamic segment in the target
 * matches a dynamic segment in the route.
 */

const ROOT = join(__dirname, '..');
const APP = join(ROOT, 'src', 'app');

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = join(dir, entry);
    return statSync(full).isDirectory() ? walk(full) : [full];
  });
}

/** Every route the app actually serves, e.g. `/lab/[unitId]/[testCode]`. */
const routes = walk(APP)
  .filter((file) => file.endsWith(`${join('page.tsx')}`))
  .map((file) => {
    // `src/app/page.tsx` is the root route; it has no directory to name it.
    const rel = relative(APP, file).replace(/\\/g, '/');
    return rel === 'page.tsx' ? '' : rel.replace(/\/page\.tsx$/, '');
  })
  .map((route) => (route ? `/${route}` : '/'));

const TARGET = /(?:href=["']([^"']+)["']|href=\{`([^`]+)`\}|href:\s*['"]([^'"]+)['"]|router\.push\(["'`]([^"'`]+))/g;

function links(): { target: string; file: string }[] {
  const out: { target: string; file: string }[] = [];
  for (const dir of [join(ROOT, 'src', 'app'), join(ROOT, 'src', 'components')]) {
    for (const file of walk(dir).filter((f) => f.endsWith('.tsx'))) {
      const source = readFileSync(file, 'utf8');
      for (const match of source.matchAll(TARGET)) {
        const target = match[1] ?? match[2] ?? match[3] ?? match[4] ?? '';
        // Internal, and not an API or asset path served by something other than a page.
        if (!target.startsWith('/') || target.startsWith('/api/')) continue;
        out.push({ target, file: relative(ROOT, file) });
      }
    }
  }
  return out;
}

/** `/lab/${id}/${code}` -> `/lab/[param]/[param]`, query and hash dropped. */
function normalise(target: string): string {
  return target.split(/[?#]/)[0].replace(/\$\{[^}]*\}/g, '[param]').replace(/\/$/, '') || '/';
}

function resolves(target: string): boolean {
  const path = normalise(target);
  if (routes.includes(path)) return true;
  return routes.some((route) => {
    if (!route.includes('[')) return false;
    const pattern = new RegExp(`^${route.replace(/\[[^\]]+\]/g, '[^/]+')}$`);
    return pattern.test(path.replace(/\[param\]/g, 'x'));
  });
}

describe('every internal link resolves to a page that exists', () => {
  const all = links();

  it('found links to check (guards against a silently empty scan)', () => {
    expect(all.length).toBeGreaterThan(8);
  });

  it('has no dead internal links', () => {
    const dead = all.filter((link) => !resolves(link.target)).map((link) => `${link.target}  <- ${link.file}`);
    expect(dead).toEqual([]);
  });

  it('serves the reference manual — the path that used to 404', () => {
    expect(routes).toContain('/reference-manual');
    expect(all.some((link) => link.target.startsWith('/reference-manual'))).toBe(true);
  });
});
