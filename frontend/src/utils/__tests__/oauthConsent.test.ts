import { describe, expect, it } from 'vitest';
import { consentErrorText, registrationNote } from '@/utils/oauthConsent';
import type { OAuthConsentRequest } from '@/types/admin';

const request = (over: Partial<OAuthConsentRequest>): OAuthConsentRequest => ({
  client_label: 'Claude Code',
  client_id: 'abc',
  registration: 'dcr',
  redirect_host: '127.0.0.1:33418',
  expires_at: '2026-12-23T12:10:00',
  ...over,
});

describe('oauthConsent', () => {
  it('names the host that vouches for a CIMD client', () => {
    expect(
      registrationNote(request({ registration: 'cimd', client_id: 'https://claude.ai/oauth/meta.json' })),
    ).toBe('Identified by the metadata claude.ai publishes.');
  });

  it('warns that a DCR client is unverified', () => {
    expect(registrationNote(request({}))).toContain('Unverified');
  });

  it('explains the errors a person can act on', () => {
    expect(consentErrorText('OAUTH_REQUEST_NOT_FOUND', 'x')).toContain('expired');
    expect(consentErrorText('OAUTH_REQUEST_OTHER_BROWSER', 'x')).toContain('another browser');
    expect(consentErrorText('PERMISSION_DENIED', 'x')).toContain('permission');
    expect(consentErrorText(undefined, 'fallback')).toBe('fallback');
  });
});
