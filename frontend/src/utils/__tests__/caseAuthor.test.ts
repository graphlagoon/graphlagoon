import { describe, expect, it } from 'vitest';
import { authorText } from '@/utils/caseAuthor';

describe('authorText', () => {
  it('names the agent and the person it acts for', () => {
    const a = { author_kind: 'agent' as const, author_email: 'Ana@test.com', agent_name: 'tracer' };
    expect(authorText(a, 'ana@test.com')).toBe('tracer for you');
    expect(authorText(a, 'bruno@test.com')).toBe('tracer for Ana@test.com');
  });
  it('falls back for an agent without a name, and leaves people as they are', () => {
    expect(authorText({ author_kind: 'agent', created_by: 'ana@test.com' })).toBe('agent · ana@test.com');
    expect(authorText({ author_kind: 'human', created_by: 'ana@test.com' })).toBe('ana@test.com');
  });
});
