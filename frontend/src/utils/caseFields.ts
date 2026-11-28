/**
 * A case type's fields (06 §1) on screen: the value as text, and the value an
 * input gives back. The server validates them (`services/case_types.py`).
 */
import type { CaseTypeField } from '@/types/investigation';

/** The HTML input for a field's type (an enum is a select, handled by the caller). */
export function fieldInputType(field: Pick<CaseTypeField, 'type'>): 'date' | 'datetime-local' | 'text' | 'number' {
  if (field.type === 'date') return 'date';
  if (field.type === 'datetime') return 'datetime-local';
  return field.type === 'text' ? 'text' : 'number';
}

/** "84,000.00", "2026-10-01", a date and time in the reader's locale, "5999" or "—". */
export function fieldText(field: Pick<CaseTypeField, 'type'>, value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if ((field.type === 'money' || field.type === 'number') && typeof value === 'number') {
    return new Intl.NumberFormat(undefined, field.type === 'money' ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : {}).format(value);
  }
  if (field.type === 'datetime') {
    const at = new Date(String(value));
    return Number.isNaN(at.getTime()) ? String(value) : at.toLocaleString();
  }
  return String(value);
}

/** What an input's text becomes for the API: numbers as numbers, empty as null (a PATCH removes it). */
export function fieldInput(field: Pick<CaseTypeField, 'type'>, text: string): string | number | null {
  const t = text.trim();
  if (!t) return null;
  if (field.type === 'money' || field.type === 'number') {
    const n = Number(t);
    return Number.isFinite(n) ? n : t;
  }
  return t;
}
