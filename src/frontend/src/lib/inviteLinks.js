import { encodeId } from "./idCodec";

const TOKEN_PARAM = "token";

/**
 * Build the shareable invite link for a pending project invitation.
 *
 * The token goes in the URL fragment, not the query string: browsers never send the
 * fragment to a server, so it stays out of request logs and Referer headers.
 */
export function buildInviteLink(invitationId, inviteToken, origin = window.location.origin) {
  const fragment = new URLSearchParams({ [TOKEN_PARAM]: inviteToken }).toString();
  return `${origin}/invitations/${encodeId(invitationId)}#${fragment}`;
}

/** Read the invite token from a location hash such as "#token=abc". */
export function readInviteTokenFromHash(hash) {
  if (typeof hash !== "string" || !hash.startsWith("#")) {
    return null;
  }
  const value = new URLSearchParams(hash.slice(1)).get(TOKEN_PARAM);
  return value && value.trim() ? value.trim() : null;
}
