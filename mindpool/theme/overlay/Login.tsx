/**
 * Overlay of dashboard/src/pages/Login/index.tsx: the upstream login page,
 * plus the desktop client's mode switch.
 */
import UpstreamLogin from "../../../dashboard/src/pages/Login/index.tsx";
import FloatingModeSwitch from "../src/ModeSwitch/FloatingModeSwitch";

export default function Login() {
  return (
    <>
      <UpstreamLogin />
      <FloatingModeSwitch />
    </>
  );
}
