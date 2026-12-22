/**
 * Overlay of dashboard/src/components/AuthGuard.tsx.
 *
 * Upstream login always lands on /chat. When a signed-out visitor opens a
 * Mindpool page that needs login (a computer asking to join work mode opens
 * /mindpool/enroll), remember it before the upstream guard sends them to
 * /login, and go back to it once the guarded area renders after login.
 */
import UpstreamAuthGuard from "../../../dashboard/src/components/AuthGuard.tsx";
import ReturnToGate from "../src/ModeSwitch/ReturnToGate";
import { rememberReturnTo } from "../src/mindpool/returnTo";
import DlpNotice from "../src/Compliance/DlpNotice";
import NoticeGate from "../src/WorkRecords/NoticeGate";
import WorkMarks from "../src/WorkMode/WorkMarks";

let checked = false;

export default function AuthGuard({ children }: { children: React.ReactNode }) {
  if (!checked && typeof window !== "undefined") {
    checked = true;
    rememberReturnTo(window.location.pathname + window.location.search);
  }
  return (
    <UpstreamAuthGuard>
      <ReturnToGate>
        {children}
        <NoticeGate />
        <DlpNotice />
        <WorkMarks />
      </ReturnToGate>
    </UpstreamAuthGuard>
  );
}
