import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, fireEvent, waitFor } from '@testing-library/vue';
import OAuthConsentView from '@/views/OAuthConsentView.vue';

const query = { request: 'req-1' };
vi.mock('vue-router', () => ({ useRoute: () => ({ query }) }));

const getOAuthRequest = vi.fn();
const answerOAuthRequest = vi.fn();
vi.mock('@/services/api', () => ({
  api: {
    getOAuthRequest: (...a: unknown[]) => getOAuthRequest(...a),
    answerOAuthRequest: (...a: unknown[]) => answerOAuthRequest(...a),
  },
}));

const assign = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  Object.defineProperty(window, 'location', { value: { ...window.location, assign }, writable: true });
  getOAuthRequest.mockResolvedValue({
    client_label: 'Claude Code',
    client_id: 'abc',
    registration: 'dcr',
    redirect_host: '127.0.0.1:33418',
    expires_at: '2026-12-23T12:10:00',
  });
});

describe('OAuthConsentView', () => {
  it('names the client, warns it is unverified, and sends the browser back on Allow', async () => {
    answerOAuthRequest.mockResolvedValue({ redirect_to: 'http://127.0.0.1:33418/cb?code=c&state=s' });
    const { findByTestId, getByTestId } = render(OAuthConsentView);
    expect((await findByTestId('oauth-client')).textContent).toBe('Claude Code');
    expect(getByTestId('oauth-registration').textContent).toContain('Unverified');
    await fireEvent.click(getByTestId('oauth-approve'));
    expect(answerOAuthRequest).toHaveBeenCalledWith('req-1', true, 'Claude Code');
    await waitFor(() => expect(assign).toHaveBeenCalledWith('http://127.0.0.1:33418/cb?code=c&state=s'));
  });

  it('declines', async () => {
    answerOAuthRequest.mockResolvedValue({ redirect_to: 'http://127.0.0.1:33418/cb?error=access_denied' });
    const { findByTestId } = render(OAuthConsentView);
    await fireEvent.click(await findByTestId('oauth-deny'));
    expect(answerOAuthRequest).toHaveBeenCalledWith('req-1', false, undefined);
  });

  it('names the agent: offers the earlier name, warns about one in use, and sends what the person chose', async () => {
    answerOAuthRequest.mockResolvedValue({ redirect_to: 'http://127.0.0.1:33418/cb?code=c' });
    getOAuthRequest.mockResolvedValue({ client_label: 'Claude Code', client_id: 'abc', registration: 'dcr', redirect_host: 'x', expires_at: '', agent_names: { suggested: 'extractor', in_use: ['Reviewer'] } });
    const { findByTestId, getByTestId, queryByTestId } = render(OAuthConsentView);
    const name = (await findByTestId('oauth-agent-name')) as HTMLInputElement;
    expect(name.value).toBe('extractor');
    expect(queryByTestId('oauth-name-taken')).toBeNull();
    await fireEvent.update(name, 'reviewer');
    expect(getByTestId('oauth-name-taken').textContent).toContain('already have an agent called “reviewer”');
    await fireEvent.update(name, ' tracer ');
    await fireEvent.click(getByTestId('oauth-approve'));
    expect(answerOAuthRequest).toHaveBeenCalledWith('req-1', true, 'tracer');
  });

  it('says why a request cannot be answered here', async () => {
    getOAuthRequest.mockRejectedValue({
      isAxiosError: true,
      response: { status: 403, data: { detail: { error: { code: 'OAUTH_REQUEST_OTHER_BROWSER', message: 'x' } } } },
    });
    const { findByTestId } = render(OAuthConsentView);
    expect((await findByTestId('oauth-consent-error')).textContent).toContain('another browser');
  });
});
