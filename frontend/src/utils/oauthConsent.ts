/**
 * Copy for the MCP-over-OAuth consent page (OAuthConsentView). Kept out of the
 * SFC so it is tested directly.
 */
import type { OAuthConsentRequest } from '@/types/admin';

/** What vouches for the client, in one line. */
export function registrationNote(request: OAuthConsentRequest): string {
  if (request.registration === 'cimd') {
    let host = request.client_id;
    try {
      host = new URL(request.client_id).host;
    } catch {
      /* keep the raw id */
    }
    return `Identified by the metadata ${host} publishes.`;
  }
  return 'Unverified: this client registered itself. Approve only if you just started it on this computer.';
}

/** The page's message for an error code from /api/oauth/requests. */
export function consentErrorText(code: string | undefined, fallback: string): string {
  switch (code) {
    case 'OAUTH_REQUEST_NOT_FOUND':
      return 'This request expired or was already answered. Start the connection again from your client.';
    case 'OAUTH_REQUEST_OTHER_BROWSER':
      return 'This request was started in another browser. Start the connection again from the client on this computer.';
    case 'PERMISSION_DENIED':
      return "You don't have the permission to use agents; ask an administrator.";
    default:
      return fallback;
  }
}
