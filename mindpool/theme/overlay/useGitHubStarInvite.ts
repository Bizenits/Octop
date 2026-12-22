/**
 * Overlay of dashboard/src/hooks/useGitHubStarInvite.tsx.
 * Employees of a company are not asked to star the upstream project on GitHub.
 */
import type { useGitHubStarInvite as upstream } from "../../../dashboard/src/hooks/useGitHubStarInvite.tsx";

export const useGitHubStarInvite: typeof upstream = () => undefined;
