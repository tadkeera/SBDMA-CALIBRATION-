import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  CAPA_ACTION_CODES,
  CAPA_ACTIONS,
  CLASSIFICATION_CODES,
  CLASSIFICATIONS,
  LEGACY_LABELS,
  ROOT_CAUSE_CODES,
  ROOT_CAUSES,
  label,
} from '../src/core/deviations';

/**
 * Hotfix 2.5.2, defect 2.
 *
 * The deviations page sent four codes the server does not define (``MATERIAL_FAILURE``,
 * ``REFERENCE_STANDARD``, ``RETRAINING``, ``MATERIAL_REPLACED``), so an investigation or
 * a closure submitted with one was refused with 422 and a deviation could never be
 * closed. A comment asking the next editor to keep the two lists in step would not have
 * prevented that and will not prevent the next one.
 *
 * This test reads the server's model — the authority — and compares it to the client's
 * vocabulary. It fails on a code the client sends that the server does not know, *and*
 * on a code the server offers that the client cannot send: both are defects, in opposite
 * directions, and the second is the quieter of the two.
 */

const MODEL_PATH = join(__dirname, '..', 'backend', 'app', 'models', 'deviations.py');

/** Pull a ``NAME = ( "A", "B", ... )`` tuple out of the model source. */
function readTuple(source: string, name: string): string[] {
  const tuple = new RegExp(`${name}\\s*=\\s*\\(([^)]*)\\)`, 's').exec(source);
  if (!tuple) throw new Error(`${name} not found in the server model — did it get renamed?`);
  return [...tuple[1].matchAll(/"([^"]+)"/g)].map((match) => match[1]);
}

const model = readFileSync(MODEL_PATH, 'utf8');

describe('deviation vocabulary matches the server model', () => {
  it('sends only the root causes the server defines', () => {
    const server = readTuple(model, 'ROOT_CAUSE_CATEGORIES');
    expect(new Set(ROOT_CAUSE_CODES)).toEqual(new Set(server));
  });

  it('sends only the CAPA actions the server defines', () => {
    const server = readTuple(model, 'CAPA_ACTIONS');
    expect(new Set(CAPA_ACTION_CODES)).toEqual(new Set(server));
  });

  it('sends only the classifications the server defines', () => {
    const server = readTuple(model, 'DEVIATION_CLASSES');
    expect(new Set(CLASSIFICATION_CODES)).toEqual(new Set(server));
  });

  it('preserves the model’s order, so the selects read the way the SOP does', () => {
    expect(ROOT_CAUSE_CODES).toEqual(readTuple(model, 'ROOT_CAUSE_CATEGORIES'));
    expect(CAPA_ACTION_CODES).toEqual(readTuple(model, 'CAPA_ACTIONS'));
  });

  it('no longer offers any of the four codes that caused the 422s', () => {
    for (const retired of ['MATERIAL_FAILURE', 'REFERENCE_STANDARD', 'RETRAINING', 'MATERIAL_REPLACED']) {
      expect(ROOT_CAUSE_CODES).not.toContain(retired);
      expect(CAPA_ACTION_CODES).not.toContain(retired);
    }
  });

  it('carries a readable label for every code in both languages', () => {
    for (const row of [...ROOT_CAUSES, ...CAPA_ACTIONS, ...CLASSIFICATIONS]) {
      expect(row.ar.trim().length).toBeGreaterThan(0);
      expect(row.en.trim().length).toBeGreaterThan(0);
      // Latin tokens leaking into the Arabic label are how a half-translated dialog ships.
      expect(row.ar).not.toBe(row.en);
    }
  });
});

describe('label() tolerates history', () => {
  it('translates a current code', () => {
    expect(label(ROOT_CAUSES, 'MICROBIAL_CONTAMINATION_NOT_A_CODE', 'en')).toContain('Unknown code');
    expect(label(ROOT_CAUSES, 'INSTRUMENT_FAULT', 'en')).toBe('Instrument fault');
    expect(label(ROOT_CAUSES, 'INSTRUMENT_FAULT', 'ar')).toBe('عطل بالجهاز');
  });

  it('renders a null code as an em dash rather than the word "null"', () => {
    expect(label(CAPA_ACTIONS, null, 'en')).toBe('—');
    expect(label(CAPA_ACTIONS, null, 'ar')).toBe('—');
  });

  it('marks a legacy code as legacy instead of hiding or mislabelling the row', () => {
    // A deviation raised before 2.5.2 carries one of these on the closed record.
    for (const legacy of Object.keys(LEGACY_LABELS)) {
      expect(label(ROOT_CAUSES, legacy, 'en')).toContain('legacy code');
      expect(label(ROOT_CAUSES, legacy, 'ar')).toContain('رمز قديم');
    }
  });

  it('keeps unknown codes visible for the auditor instead of blanking them', () => {
    expect(label(ROOT_CAUSES, 'SOMETHING_NEW', 'en')).toBe('Unknown code: SOMETHING_NEW');
  });
});
